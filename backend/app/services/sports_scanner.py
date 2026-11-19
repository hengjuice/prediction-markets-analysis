"""Edge-based prediction-market scanner.

Ported from the repo root's ``sports_betting_bot.py``. The bot does not invent
probabilities — supply your own estimates by outcome token id, and it finds
positive-edge opportunities and reports (or, if live, fires) them. This is a
stateless, one-shot strategy: no positions are persisted for it (see the
"managed" strategy in ``managed_positions.py`` for persisted positions).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from app.clients.trading_desk_client import TradingDeskClient, TradingDeskError
from app.config import get_settings
from app.services import market_parsing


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

        Each opportunity is Kelly-sized as a fraction of the *original*
        bankroll (so per-bet sizing doesn't shrink just because other
        opportunities were found earlier in the same scan), but is also
        capped by whatever bankroll remains uncommitted after prior
        opportunities in this same call — so one run can never plan to
        commit more than the starting bankroll in total.
        """
        if bankroll is None:
            bankroll = await self._get_bankroll()
        remaining_bankroll = bankroll
        markets = await self.client.list_markets(active=True, keyword=self.config.keyword)
        opportunities: list[Opportunity] = []

        for market in market_parsing.market_list(markets):
            question = str(market.get("question") or market.get("title") or "Unnamed market")
            for outcome, token_id in market_parsing.outcomes(market):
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
                price = market_parsing.number(estimate, "price", "estimated_price", "execution_price")
                # Unknown fee data must never make a strategy look profitable.
                try:
                    from app.services.order_rules import decimal_value

                    fee_rate = float(decimal_value(fee["fee_rate"]))
                    exponent = float(decimal_value(fee.get("fee_exponent", 1)))
                    if fee_rate < 0 or not 0 <= exponent <= 10 or not 0 < price < 1:
                        continue
                except (KeyError, ValueError, TypeError):
                    continue
                effective_cost = price + fee_rate * (price * (1 - price)) ** exponent
                edge = probability - effective_cost
                if edge < self.config.min_edge:
                    continue
                stake = min(self._stake(probability, effective_cost, bankroll), remaining_bankroll)
                stake = round(max(0.0, stake), 2)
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
                    remaining_bankroll -= stake
        return sorted(opportunities, key=lambda item: item.edge, reverse=True)

    async def run(self, probabilities: Mapping[str, float]) -> list[Opportunity]:
        opportunities = await self.find_opportunities(probabilities)
        if self.config.live and str(get_settings().live_trading) != "1":
            raise RuntimeError("live trading requires LIVE_TRADING=1 for this deployment")
        for opportunity in opportunities:
            if self.config.live:
                await self.client.place_market_order(
                    opportunity.token_id,
                    "buy",
                    opportunity.stake,
                    order_type="FOK",
                    client_order_id=f"sports-bot-{opportunity.token_id}-{int(opportunity.stake * 100)}",
                )
        return opportunities

    async def _get_bankroll(self) -> float:
        balance = await self.client.balance()
        return market_parsing.number(balance, "balance", "available", "amount")

    def _stake(self, probability: float, price: float, bankroll: float) -> float:
        if price <= 0:
            return 0.0
        odds = (1 - price) / price
        kelly = max(0.0, (probability * odds - (1 - probability)) / odds)
        return round(
            min(
                self.config.max_bet,
                bankroll * self.config.bankroll_fraction,
                bankroll * kelly * self.config.kelly_fraction,
            ),
            2,
        )
