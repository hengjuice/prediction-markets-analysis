from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator


class ExitRequest(BaseModel):
    confirm: bool = False
    order_type: Literal["market", "limit"] = "market"
    limit_price: float | None = Field(default=None, gt=0, lt=1)

    @model_validator(mode="after")
    def _limit_needs_price(self) -> "ExitRequest":
        if self.order_type == "limit" and self.limit_price is None:
            raise ValueError("limit_price is required when order_type is 'limit'")
        return self


class RiskAdjustRequest(BaseModel):
    stop_loss: float | None = Field(default=None, gt=0, lt=1)
    take_profit: float | None = Field(default=None, gt=0)


class OpenPositionRequest(BaseModel):
    condition_id: str
    token_id: str
    question: str
    outcome: str
    order_type: Literal["market", "limit"] = "market"
    stake: float | None = Field(default=None, gt=0)
    shares: float | None = Field(default=None, gt=0)
    limit_price: float | None = Field(default=None, gt=0, lt=1)
    stop_loss: float | None = Field(default=None, gt=0, lt=1)
    take_profit: float | None = Field(default=None, gt=0)
    confirm: bool = False

    @model_validator(mode="after")
    def _validate_sizing(self) -> "OpenPositionRequest":
        if (self.stake is None) == (self.shares is None):
            raise ValueError("provide exactly one of stake or shares")
        if self.order_type == "limit":
            if self.limit_price is None:
                raise ValueError("limit_price is required when order_type is 'limit'")
            if self.shares is None:
                raise ValueError("limit orders must be sized in shares, not a dollar stake")
        return self
