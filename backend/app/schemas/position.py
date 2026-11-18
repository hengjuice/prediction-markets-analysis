from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator


class ExitRequest(BaseModel):
    time_in_force: Literal["GTC", "GTD"] = "GTC"
    expiration: int | None = Field(default=None, gt=0)
    max_slippage: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    request_id: str = Field(min_length=8, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    confirm: bool = False
    order_type: Literal["market", "limit"] = "market"
    limit_price: float | None = Field(default=None, gt=0, lt=1)

    @model_validator(mode="after")
    def _limit_needs_price(self) -> "ExitRequest":
        if self.order_type == "limit" and self.limit_price is None:
            raise ValueError("limit_price is required when order_type is 'limit'")
        from app.services.advanced_order_rules import validate_duration
        if self.order_type == "limit":
            validate_duration(self.time_in_force, self.expiration, check_future=False)
        elif self.time_in_force != "GTC" or self.expiration is not None:
            raise ValueError("Expiry is only available for limit orders")
        return self


class RiskAdjustRequest(BaseModel):
    stop_loss_enabled: bool | None = None
    take_profit_enabled: bool | None = None
    trailing_stop: float | None = Field(default=None, gt=0, lt=1, allow_inf_nan=False)
    stop_loss: float | None = Field(default=None, gt=0, lt=1)
    take_profit: float | None = Field(default=None, gt=0, allow_inf_nan=False)


class OpenPositionRequest(BaseModel):
    stop_loss_enabled: bool = True
    take_profit_enabled: bool = True
    trailing_stop: float | None = Field(default=None, gt=0, lt=1, allow_inf_nan=False)
    time_in_force: Literal["GTC", "GTD"] = "GTC"
    expiration: int | None = Field(default=None, gt=0)
    max_slippage: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    request_id: str = Field(min_length=8, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    side: Literal["buy", "sell"] = "buy"
    condition_id: str
    token_id: str
    question: str
    outcome: str
    order_type: Literal["market", "limit"] = "market"
    stake: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    shares: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    limit_price: float | None = Field(default=None, gt=0, lt=1)
    stop_loss: float | None = Field(default=None, gt=0, lt=1)
    take_profit: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    confirm: bool = False

    @model_validator(mode="after")
    def _validate_sizing(self) -> "OpenPositionRequest":
        if (self.stake is None) == (self.shares is None):
            raise ValueError("provide exactly one of stake or shares")
        if self.order_type == "limit":
            if self.limit_price is None:
                raise ValueError("limit_price is required when order_type is 'limit'")
        from app.services.advanced_order_rules import validate_duration
        if self.order_type == "limit":
            validate_duration(self.time_in_force, self.expiration, check_future=False)
        elif self.time_in_force != "GTC" or self.expiration is not None:
            raise ValueError("Expiry is only available for limit orders")
        return self
