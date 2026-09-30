"""Preview or place small bets on selected teams playing tomorrow.

Default behavior is a dry run. A live run requires both ``--live`` and
``SPORTS_BOT_LIVE=1``. The script uses the API's market data and does not
claim to predict winners.
"""

from __future__ import annotations

import argparse
import asyncio
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from dotenv import load_dotenv

from sports_betting_bot import SportsBettingBot
from trading_desk_client import TradingDeskClient, TradingDeskError

load_dotenv()


TEAMS = ("Newcastle United", "Real Betis", "Como", "Roma", "Inter")
TEAM_QUESTION_NAMES = {
    "newcastle united": ("newcastle united fc",),
    "real betis": ("real betis balompié", "real betis balompie"),
    "como": ("como 1907",),
    "roma": ("as roma",),
    "inter": ("fc internazionale milano",),
}


def tomorrow_utc() -> datetime.date:
    return (datetime.now(timezone.utc) + timedelta(days=1)).date()


def market_date(market: dict[str, Any]) -> datetime.date | None:
    for key in ("endDate", "end_date", "closeTime", "close_time", "startDate", "start_date"):
        value = market.get(key)
        if not value:
            continue
        try:
            return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date()
        except ValueError:
            continue
    return None


def is_tomorrow(market: dict[str, Any], target: datetime.date) -> bool:
    date = market_date(market)
    return date == target


def find_team_token(market: dict[str, Any], team: str) -> str | None:
    team_lower = team.casefold()
    for outcome, token_id in SportsBettingBot._outcomes(market):
        if outcome.casefold() == team_lower:
            return token_id
    question = str(market.get("question") or market.get("title") or "").casefold()
    names = TEAM_QUESTION_NAMES.get(team_lower, (team_lower,))
    if any(name in question for name in names) and "win" in question:
        for outcome, token_id in SportsBettingBot._outcomes(market):
            if outcome.casefold() == "yes":
                return token_id
    return None


async def run(args: argparse.Namespace) -> None:
    target = tomorrow_utc()
    async with TradingDeskClient(
        os.environ["BASE_URL"],
        email=os.environ.get("USER_EMAIL"),
        password=os.environ.get("USER_PASSWORD"),
    ) as client:
        await client.login()
        seen_tokens: set[str] = set()
        bets: list[tuple[str, str, str, float, float]] = []

        for team in TEAMS:
            response = await client.list_markets(active=True, keyword=team)
            matches = []
            for market in SportsBettingBot._market_list(response):
                question = str(market.get("question") or market.get("title") or "Unnamed market")
                token_id = find_team_token(market, team)
                if token_id and is_tomorrow(market, target) and token_id not in seen_tokens:
                    matches.append((question, token_id))
            if not matches:
                print(f"{team}: no matching market found for {target.isoformat()}")
                continue
            if len(matches) > 1:
                print(f"{team}: multiple matching markets found; skipping to avoid ambiguity")
                for question, _ in matches:
                    print(f"  - {question}")
                continue

            question, token_id = matches[0]
            try:
                estimate = await client.price_estimate(token_id, "buy", args.stake, "FOK")
                fee = await client.fee_rate(token_id)
                price = SportsBettingBot._number(
                    estimate, "price", "estimated_price", "execution_price"
                )
                fee_rate = SportsBettingBot._number(fee, "fee_rate", default=0)
            except (TradingDeskError, ValueError) as error:
                print(f"{team}: unable to price {question}: {error}")
                continue
            total = args.stake * (1 + fee_rate * (1 - price))
            bets.append((team, question, token_id, price, total))
            seen_tokens.add(token_id)

        if not bets:
            print("No unambiguous bets are ready.")
            return
        if len(bets) * args.stake > args.max_total:
            print(
                f"Exposure ${len(bets) * args.stake:.2f} exceeds --max-total "
                f"${args.max_total:.2f}; no orders placed."
            )
            return

        print(f"Target date: {target.isoformat()} (UTC)")
        for team, question, _, price, total in bets:
            print(f"{team} | {question} | price={price:.4f} estimated debit=${total:.2f}")

        if not args.live:
            print("Dry run only: no orders were placed.")
            return
        if os.environ.get("LIVE_TRADING") != "1":
            raise RuntimeError("live trading requires LIVE_TRADING=1 in .env")

        for team, question, token_id, _, _ in bets:
            await client.place_market_order(
                token_id,
                "buy",
                args.stake,
                order_type="FOK",
                client_order_id=f"tomorrow-{target.isoformat()}-{team.casefold().replace(' ', '-')}",
            )
            print(f"Placed ${args.stake:.2f} FOK order for {team}: {question}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stake", type=float, default=1.0, help="pUSD per team, default: 1")
    parser.add_argument("--max-total", type=float, default=5.0, help="maximum total pUSD")
    parser.add_argument("--live", action="store_true", help="place live orders")
    args = parser.parse_args()
    if args.stake <= 0 or args.max_total <= 0:
        parser.error("--stake and --max-total must be positive")
    return args


if __name__ == "__main__":
    asyncio.run(run(parse_args()))