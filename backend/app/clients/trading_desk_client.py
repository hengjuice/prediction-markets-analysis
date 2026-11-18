"""Async Python wrapper for the Trading Desk API (see TRADER_GUIDE.md)."""

from __future__ import annotations

import asyncio
from typing import Any, Iterable

import httpx

from app.safety import assert_live_enabled


class TradingDeskError(Exception):
    """Raised for any non-2xx response. Carries the status code and parsed body."""

    def __init__(self, status_code: int, body: Any):
        self.status_code = status_code
        self.body = body
        super().__init__(f"{status_code}: {body}")


class TradingDeskClient:
    """Thin async client for the Trading Desk API.

    Endpoints marked "onboarded" in TRADER_GUIDE.md require a JWT (via
    login()) AND server-side provisioned credentials + a deployed deposit
    wallet; a missing piece comes back as a single 403 naming what's absent.
    """

    def __init__(
        self,
        base_url: str,
        email: str | None = None,
        password: str | None = None,
        token: str | None = None,
        timeout: float = 30,
    ):
        self.email = email
        self.password = password
        self.token = token
        self._client = httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=timeout)

    async def __aenter__(self) -> "TradingDeskClient":
        return self

    async def __aexit__(self, *exc_info) -> None:
        if self.token:
            try:
                await self.logout()
            except TradingDeskError:
                pass
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json: dict | None = None,
        auth: bool = True,
    ) -> Any:
        headers = {}
        if auth:
            if not self.token:
                raise TradingDeskError(401, "not logged in — call login() first")
            headers["Authorization"] = f"Bearer {self.token}"

        params = {k: v for k, v in (params or {}).items() if v is not None}

        for attempt in range(3 if method == "GET" else 1):
            try:
                resp = await self._client.request(method, path, params=params or None, json=json, headers=headers)
            except httpx.TransportError:
                if method != "GET" or attempt == 2:
                    raise
                await asyncio.sleep(0.5 * (2 ** attempt))
                continue
            if method != "GET" or resp.status_code not in {429, 502, 503, 504} or attempt == 2:
                break
            try:
                delay = min(10, max(0.5, float(resp.headers.get("retry-after", 0.5 * (2 ** attempt)))))
            except ValueError:
                delay = 0.5 * (2 ** attempt)
            await asyncio.sleep(delay)
        try:
            data = resp.json()
        except ValueError:
            data = resp.text

        if not resp.is_success:
            raise TradingDeskError(resp.status_code, data)
        return data

    # ---- Onboarding & session -------------------------------------------

    async def register(self, email: str | None = None, password: str | None = None) -> dict:
        email = email or self.email
        password = password or self.password
        data = await self._request(
            "POST",
            "/v1/auth/register",
            json={"email": email, "password": password},
            auth=False,
        )
        if data.get("access_token"):
            self.token = data["access_token"]
        return data

    async def get_me(self) -> dict:
        return await self._request("GET", "/v1/users/me")

    async def login(self, email: str | None = None, password: str | None = None) -> dict:
        email = email or self.email
        password = password or self.password
        data = await self._request(
            "POST",
            "/v1/auth/login",
            json={"email": email, "password": password},
            auth=False,
        )
        self.token = data["access_token"]
        return data

    async def health(self) -> dict:
        return await self._request("GET", "/health", auth=False)

    async def logout(self) -> None:
        await self._request("POST", "/v1/auth/logout")
        self.token = None

    async def wait_until_ready(self, poll_seconds: float = 5, timeout: float = 300) -> dict:
        """Poll GET /v1/users/me until credential_status == 'ready'."""
        loop = asyncio.get_event_loop()
        deadline = loop.time() + timeout
        while True:
            me = await self.get_me()
            if me.get("credential_status") == "ready":
                return me
            if loop.time() >= deadline:
                raise TimeoutError(f"still {me.get('credential_status')!r} after {timeout}s")
            await asyncio.sleep(poll_seconds)

    # ---- Markets — read-only (no funds) ----------------------------------

    async def list_markets(
        self,
        limit: int | None = None,
        active: bool | None = None,
        closed: bool | None = None,
        keyword: str | None = None,
    ) -> dict:
        return await self._request(
            "GET",
            "/v1/markets",
            params={"limit": limit, "active": active, "closed": closed, "keyword": keyword},
        )

    async def orderbook(self, token_id: str) -> dict:
        return await self._request("GET", f"/v1/markets/orderbook/{token_id}")

    async def price_estimate(
        self, token_id: str, side: str, amount: float | str, order_type: str = "FOK"
    ) -> dict:
        return await self._request(
            "GET",
            f"/v1/markets/price-estimate/{token_id}",
            params={"side": side, "amount": amount, "order_type": order_type},
        )

    async def tick_size(self, token_id: str) -> dict:
        return await self._request("GET", f"/v1/markets/tick-size/{token_id}")

    async def fee_rate(self, token_id: str) -> dict:
        return await self._request("GET", f"/v1/markets/fee-rate/{token_id}")

    async def last_trade_price(self, token_id: str) -> dict:
        return await self._request("GET", f"/v1/markets/last-trade-price/{token_id}")

    async def clob_info(self, condition_id: str) -> dict:
        return await self._request("GET", f"/v1/markets/clob-info/{condition_id}")

    async def market_detail(self, condition_id: str) -> dict:
        return await self._request("GET", f"/v1/markets/detail/{condition_id}")

    # ---- Orders — limit (real funds) -------------------------------------

    async def place_limit_order(
        self,
        token_id: str,
        side: str,
        price: float | str,
        size: float | str,
        order_type: str = "GTC",
        client_order_id: str | None = None,
        expiration: int | None = None,
        condition_id: str | None = None,
    ) -> dict:
        assert_live_enabled()
        from app.services.order_rules import validate_order
        from app.services.advanced_order_rules import validate_duration
        validate_duration(order_type, expiration)
        await validate_order(self, token_id, condition_id, price, size)
        body: dict[str, Any] = {
            "token_id": token_id,
            "side": side,
            "price": str(price),
            "size": str(size),
            "order_type": order_type,
        }
        if client_order_id is not None:
            body["client_order_id"] = client_order_id
        if expiration is not None:
            body["expiration"] = expiration
        return await self._request("POST", "/v1/orders", json=body)

    async def list_open_orders(
        self, market: str | None = None, asset_id: str | None = None
    ) -> dict:
        return await self._request(
            "GET", "/v1/orders", params={"market": market, "asset_id": asset_id}
        )

    async def get_order(self, clob_order_id: str) -> dict:
        return await self._request("GET", f"/v1/orders/{clob_order_id}")

    async def cancel_order(self, clob_order_id: str) -> dict:
        assert_live_enabled()
        return await self._request("DELETE", f"/v1/orders/{clob_order_id}")

    # ---- Market order — real funds, fills immediately ---------------------

    async def place_market_order(
        self,
        token_id: str,
        side: str,
        amount: float | str,
        order_type: str = "FOK",
        client_order_id: str | None = None,
    ) -> dict:
        assert_live_enabled()
        body: dict[str, Any] = {
            "token_id": token_id,
            "side": side,
            "amount": str(amount),
            "order_type": order_type,
        }
        if client_order_id is not None:
            body["client_order_id"] = client_order_id
        return await self._request("POST", "/v1/orders/market", json=body)

    # ---- Bulk cancels -------------------------------------------------------

    async def cancel_batch(self, order_ids: Iterable[str]) -> dict:
        assert_live_enabled()
        return await self._request(
            "POST", "/v1/orders/cancel-batch", json={"order_ids": list(order_ids)}
        )

    async def cancel_all(self) -> dict:
        assert_live_enabled()
        return await self._request("POST", "/v1/orders/cancel-all")

    async def cancel_market(self, market: str, asset_id: str | None = None) -> dict:
        assert_live_enabled()
        body: dict[str, Any] = {"market": market}
        if asset_id is not None:
            body["asset_id"] = asset_id
        return await self._request("POST", "/v1/orders/cancel-market", json=body)

    # ---- Trades & balance — read-only ----------------------------------------

    async def trade_history(
        self,
        market: str | None = None,
        asset_id: str | None = None,
        before: int | None = None,
        after: int | None = None,
        next_cursor: str | None = None,
    ) -> dict:
        return await self._request(
            "GET",
            "/v1/trades",
            params={
                "market": market,
                "asset_id": asset_id,
                "before": before,
                "after": after,
                "next_cursor": next_cursor,
            },
        )

    async def balance(self, asset_type: str | None = None, token_id: str | None = None) -> dict:
        return await self._request(
            "GET", "/v1/balance", params={"asset_type": asset_type, "token_id": token_id}
        )

    async def balance_sync(
        self, asset_type: str | None = None, token_id: str | None = None
    ) -> dict:
        return await self._request(
            "POST", "/v1/balance/sync", params={"asset_type": asset_type, "token_id": token_id}
        )
