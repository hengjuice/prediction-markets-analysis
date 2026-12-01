"""Durable idempotency for manual new orders, exits, and replacements.

An uncertain submission is never resent by a retry or status check. The
original exchange payload and stable client_order_id are retained for review.
"""

import asyncio
import hashlib
import json
import logging
from datetime import UTC

import httpx
from fastapi import HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError
from app.db.models import OrderSubmission

logger = logging.getLogger(__name__)
submission_lock = asyncio.Lock()


async def update_submission(session, request_id, **values):
    row = await session.get(OrderSubmission, request_id, populate_existing=True)
    if row is None:
        raise RuntimeError("Submission record missing")
    for key, value in values.items():
        setattr(row, key, value)
    await session.commit()
    return row


class SubmissionClient:
    """Run client validation normally, recording only actual exchange writes."""

    def __init__(self, source, session, request_id, allow_multiple=False):
        self.source = source
        self.session = session
        self.request_id = request_id
        self.accepted_write = False
        self.uncertain_write = False
        self.latest_quotes = {}
        self.placed = 0
        self.allow_multiple = allow_multiple

    def __getattr__(self, name):
        return getattr(self.source, name)

    async def price_estimate(self, token_id, side, amount, order_type="FOK"):
        response = await self.source.price_estimate(token_id, side, amount, order_type)
        if isinstance(response, dict):
            price = next(
                (
                    response[key]
                    for key in ("price", "estimated_price", "execution_price")
                    if response.get(key) is not None
                ),
                None,
            )
            self.latest_quotes[(token_id, side)] = {"price": price, "amount": amount}
        return response

    async def place_limit_order(self, *args, **kwargs):
        return await TradingDeskClient.place_limit_order(self, *args, **kwargs)

    async def place_market_order(self, *args, **kwargs):
        return await TradingDeskClient.place_market_order(self, *args, **kwargs)

    async def cancel_order(self, *args, **kwargs):
        return await TradingDeskClient.cancel_order(self, *args, **kwargs)

    async def _request(self, method, path, **kwargs):
        async with submission_lock:
            return await self._checked_request(method, path, **kwargs)

    async def _checked_request(self, method, path, **kwargs):
        placement = method == "POST" and path in {"/v1/orders", "/v1/orders/market"}
        cancellation = method == "DELETE" and path.startswith("/v1/orders/")
        if not placement and not cancellation:
            return await self.source._request(method, path, **kwargs)
        if placement:
            if self.placed and not self.allow_multiple:
                raise RuntimeError("A submission cannot place more than one order")
            self.placed += 1
            suffix = f"-{self.placed}" if self.placed > 1 else ""
            kwargs["json"] = {**(kwargs.get("json") or {}), "client_order_id": f"tc-{self.request_id}{suffix}"}
        row = await self.session.get(OrderSubmission, self.request_id, populate_existing=True)
        body = kwargs.get("json") or {}
        if placement:
            from app.services.trading_controls import check_order

            await check_order(self.source, self.session, row, path, body)
        attempts = [
            *(row.exchange_requests_json or []),
            {
                "method": method,
                "path": path,
                "body": kwargs.get("json"),
                "quote": self.latest_quotes.get((body.get("token_id"), body.get("side"))),
            },
        ]
        # Commit identity and exact wire terms before sending anything.
        await update_submission(self.session, self.request_id, status="SUBMITTING", exchange_requests_json=attempts)
        try:
            response = await self.source._request(method, path, **kwargs)
        except TradingDeskError as error:
            # Conflict/in-flight and server failures cannot prove no execution.
            if error.status_code not in {400, 401, 403, 404, 422}:
                self.uncertain_write = True
            raise
        except (httpx.HTTPError, TimeoutError, asyncio.CancelledError):
            self.uncertain_write = True
            raise
        self.accepted_write = True
        attempts[-1]["response"] = response if isinstance(response, dict) else None
        exchange_id = (
            (response.get("clob_order_id") or response.get("order_id") or response.get("orderID"))
            if isinstance(response, dict)
            else None
        )
        values = {
            "exchange_requests_json": attempts,
            "status": "ACCEPTED" if placement else "CHECKING",
            "exchange_response_json": response if isinstance(response, dict) else None,
        }
        if placement and exchange_id:
            values["exchange_order_id"] = str(exchange_id)
        await update_submission(self.session, self.request_id, **values)
        return response


def _iso(value):
    return value.replace(tzinfo=UTC).isoformat() if value.tzinfo is None else value.isoformat()


def submission_status(row):
    messages = {
        "CHECKING": "Checking order status. Do not submit another order for the same action.",
        "SUBMITTING": "Submission is in progress or its response was interrupted. No retry has been sent.",
        "ACCEPTED": "The exchange responded; local confirmation is still pending. Do not resubmit.",
        "UNCERTAIN": "The outcome needs verification. Check open orders and trade history; this submission will not be resent.",
        "COMPLETED": "Submission completed. Repeated requests return the saved result without another order.",
        "REJECTED": "Submission was rejected before a successful exchange write. Correct the issue before a new attempt.",
    }
    attempts = row.exchange_requests_json or []
    last = attempts[-1] if attempts else {}
    stage = (
        "Complete"
        if row.status == "COMPLETED"
        else "Rejected"
        if row.status == "REJECTED"
        else "Cancelling original order"
        if last.get("method") == "DELETE" and not last.get("response")
        else "Confirming cancellation"
        if last.get("method") == "DELETE"
        else "Submitting replacement"
        if last.get("method") == "POST" and not last.get("response")
        else "Confirming local state"
        if last
        else "Validating terms"
    )
    return {
        "stage": stage,
        "request_id": row.request_id,
        "operation": row.operation,
        "status": row.status,
        "message": messages[row.status],
        "error": row.error_message,
        "exchange_order_id": row.exchange_order_id,
        "question": row.request_json.get("question"),
        "side": row.request_json.get("side"),
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def _saved_response(row):
    if row.status == "COMPLETED":
        return {**row.response_json, "request_id": row.request_id, "submission_status": "COMPLETED"}
    if row.status == "REJECTED":
        raise HTTPException(row.error_code or 400, row.error_message or "Submission rejected")
    return JSONResponse(status_code=202, content={**submission_status(row), "submission_status": "CHECKING"})


async def execute_submission(session, client, request_id, operation, payload, callback, allow_multiple=False):
    fingerprint = hashlib.sha256(
        json.dumps(
            {"operation": operation, "payload": payload}, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()
    row = await session.get(OrderSubmission, request_id)
    if row is not None:
        if row.fingerprint != fingerprint:
            raise HTTPException(409, "This request_id belongs to different order terms; check the original submission")
        return _saved_response(row)
    row = OrderSubmission(
        request_id=request_id,
        operation=operation,
        fingerprint=fingerprint,
        request_json=payload,
        status="CHECKING",
        exchange_requests_json=[],
    )
    session.add(row)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        row = await session.get(OrderSubmission, request_id, populate_existing=True)
        if row is None or row.fingerprint != fingerprint:
            raise HTTPException(409, "Request identity conflicts with an existing submission") from None
        return _saved_response(row)
    guarded = SubmissionClient(client, session, request_id, allow_multiple=allow_multiple)
    try:
        result = await callback(guarded)
        if not isinstance(result, dict):
            raise RuntimeError("Invalid submission result")
        if guarded.uncertain_write:
            row = await update_submission(
                session,
                request_id,
                status="UNCERTAIN",
                error_message="One or more exchange responses were uncertain; the submission will not be resent",
            )
            return _saved_response(row)
        row = await update_submission(session, request_id, status="COMPLETED", response_json=result)
        return _saved_response(row)
    except asyncio.CancelledError:
        await session.rollback()
        await update_submission(
            session,
            request_id,
            status="UNCERTAIN",
            error_message="Request interrupted; verify its outcome before submitting again",
        )
        raise
    except Exception as error:
        await session.rollback()
        uncertain = guarded.accepted_write or guarded.uncertain_write
        if isinstance(error, HTTPException):
            code, message = error.status_code, str(error.detail)
        elif isinstance(error, TradingDeskError):
            code, message = (error.status_code if error.status_code < 500 else 502), str(error.body)
        elif isinstance(error, (httpx.HTTPError, TimeoutError)):
            code, message = 503, "Connection interrupted while checking or submitting the order"
        else:
            logger.exception("Manual submission could not be completed")
            code, message = 500, "Submission could not be completed; check its saved status"
        row = await update_submission(
            session, request_id, status="UNCERTAIN" if uncertain else "REJECTED", error_code=code, error_message=message
        )
        return _saved_response(row)
