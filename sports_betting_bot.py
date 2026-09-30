"""Small, risk-limited sports prediction-market bot.

The bot does not invent probabilities. Supply your own estimates by outcome
token id, then it finds positive-edge opportunities and reports them. Live
orders require both ``live=True`` and ``SPORTS_BOT_LIVE=1``.
"""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass
from typing import Any, Mapping

from dotenv import load_dotenv

from trading_desk_client import TradingDeskClient, TradingDeskError

load_dotenv()


@dataclass(frozen=True)
class BotConfig:
    keyword: str = "sports"
    max_bet: float = 5.0
    bankroll_fraction: float = 0.02
    min_edge: float = 0.05
    kelly_fraction: float = 0.25
    live: bool = False


@dataclass(frozen=True)
class Opportunity:
    question: str
    outcome: str
    token_id: str
    probability: float
    price: float
    fee_rate: float
    stake: float
    edge: float


class SportsBettingBot:
    def __init__(self, client: TradingDeskClient, config: BotConfig | None = None):
        self.client = client
        self.config = config or BotConfig()

    async def find_opportunities(
        self, probabilities: Mapping[str, float], bankroll: float | None = None
    ) -> list[Opportunity]:
        """Return positive-edge BUY opportunities without placing orders.

        ``probabilities`` maps an outcome token id to your estimated chance of
        that outcome winning, expressed from 0 to 1.
        """
        if bankroll is None:
            bankroll = await self._get_bankroll()
        markets = await self.client.list_markets(active=True, keyword=self.config.keyword)
        opportunities: list[Opportunity] = []

        for market in self._market_list(markets):
            question = str(market.get("question") or market.get("title") or "Unnamed market")
            for outcome, token_id in self._outcomes(market):
                if token_id not in probabilities:
                    continue
                probability = float(probabilities[token_id])
                if not 0 < probability < 1:
                    raise ValueError(f"probability for {token_id} must be between 0 and 1")
                try:
                    estimate = await self.client.price_estimate(token_id, "buy", 1, "FOK")
                    fee = await self.client.fee_rate(token_id)
                except TradingDeskError:
                    continue
                price = self._number(estimate, "price", "estimated_price", "execution_price")
                fee_rate = self._number(fee, "fee_rate", default=0)
                effective_cost = price * (1 + fee_rate * (1 - price))
                edge = probability - effective_cost
                if edge < self.config.min_edge:
                    continue
                stake = self._stake(probability, effective_cost, bankroll)
                if stake > 0:
                    opportunities.append(
                        Opportunity(
                            question=question,
                            outcome=outcome,
                            token_id=token_id,
                            probability=probability,
                            price=price,
                            fee_rate=fee_rate,
                            stake=stake,
                            edge=edge,
                        )
                    )
        return sorted(opportunities, key=lambda item: item.edge, reverse=True)

    async def run(self, probabilities: Mapping[str, float]) -> list[Opportunity]:
        opportunities = await self.find_opportunities(probabilities)
        if self.config.live and os.environ.get("LIVE_TRADING") != "1":
            raise RuntimeError("live trading requires LIVE_TRADING=1 in .env")
        for opportunity in opportunities:
            print(
                f"{opportunity.question} | {opportunity.outcome} | "
                f"price={opportunity.price:.4f} edge={opportunity.edge:.2%} "
                f"stake=${opportunity.stake:.2f}"
            )
            if self.config.live:
                await self.client.place_market_order(
                    opportunity.token_id,
                    "buy",
                    opportunity.stake,
                    order_type="FOK",
                    client_order_id=f"sports-bot-{opportunity.token_id}-{int(opportunity.stake * 100)}",
                )
        if not opportunities:
            print("No opportunities met the configured edge and risk limits.")
        elif not self.config.live:
            print("Dry run only: no orders were placed.")
        return opportunities

    async def _get_bankroll(self) -> float:
        balance = await self.client.balance()
        return self._number(balance, "balance", "available", "amount")

    def _stake(self, probability: float, price: float, bankroll: float) -> float:
        odds = (1 - price) / price
        kelly = max(0.0, (probability * odds - (1 - probability)) / odds)
        return round(min(self.config.max_bet, bankroll * self.config.bankroll_fraction,
                         bankroll * kelly * self.config.kelly_fraction), 2)

    @staticmethod
    def _market_list(data: Any) -> list[dict[str, Any]]:
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        for key in ("markets", "data", "items", "results"):
            value = data.get(key) if isinstance(data, dict) else None
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
        return []

    @staticmethod
    def _outcomes(market: Mapping[str, Any]) -> list[tuple[str, str]]:
        tokens = market.get("tokens")
        if isinstance(tokens, list):
            results = []
            for token in tokens:
                if not isinstance(token, dict):
                    continue
                token_id = token.get("token_id") or token.get("tokenId")
                if token_id:
                    results.append((str(token.get("outcome", "unknown")), str(token_id)))
            return results
        ids = market.get("clobTokenIds") or market.get("clob_token_ids") or []
        outcomes = market.get("outcomes") or [f"outcome-{index}" for index in range(len(ids))]
        if isinstance(ids, str):
            ids = json.loads(ids)
        if isinstance(outcomes, str):
            outcomes = json.loads(outcomes)
        return list(zip(map(str, outcomes), map(str, ids)))

    @staticmethod
    def _number(data: Any, *keys: str, default: float | None = None) -> float:
        for key in keys:
            value = data.get(key) if isinstance(data, dict) else None
            if value is not None:
                return float(value)
        if default is not None:
            return default
        raise ValueError(f"response did not contain any of {keys}")


async def main() -> None:
    signals = json.loads(os.environ.get("SPORTS_BOT_SIGNALS", "{}"))
    config = BotConfig(
        keyword=os.environ.get("SPORTS_BOT_KEYWORD", "sports"),
        max_bet=float(os.environ.get("SPORTS_BOT_MAX_BET", "5")),
        bankroll_fraction=float(os.environ.get("SPORTS_BOT_BANKROLL_FRACTION", "0.02")),
        min_edge=float(os.environ.get("SPORTS_BOT_MIN_EDGE", "0.05")),
        live=os.environ.get("SPORTS_BOT_LIVE") == "1",
    )
    async with TradingDeskClient(
        os.environ["BASE_URL"],
        email=os.environ.get("USER_EMAIL"),
        password=os.environ.get("USER_PASSWORD"),
    ) as client:
        await client.login()
        await SportsBettingBot(client, config).run(signals)


if __name__ == "__main__":
    asyncio.run(main())