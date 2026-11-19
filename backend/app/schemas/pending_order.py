from __future__ import annotations

from pydantic import BaseModel, Field, model_validator


class CancelSelectedRequest(BaseModel):
    confirm: bool = False
    order_ids: list[int] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def _positive_ids(self):
        if any(value <= 0 for value in self.order_ids):
            raise ValueError("order_ids must be positive")
        return self


class CancelMarketRequest(BaseModel):
    confirm: bool = False
    market: str = Field(min_length=1)
    asset_id: str | None = Field(default=None, min_length=1)


class TrackPendingOrderRequest(BaseModel):
    confirm: bool = False
    stop_loss: float = Field(gt=0, lt=1, allow_inf_nan=False)
    take_profit: float = Field(gt=0, allow_inf_nan=False)


class EditPendingOrderRequest(BaseModel):
    stop_loss_enabled: bool | None = None
    take_profit_enabled: bool | None = None
    trailing_stop: float | None = Field(default=None, gt=0, lt=1, allow_inf_nan=False)
    time_in_force: str | None = Field(default=None, pattern=r"^(GTC|GTD)$")
    expiration: int | None = Field(default=None, gt=0)
    request_id: str | None = Field(default=None, min_length=8, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    confirm: bool = False
    price: float | None = Field(default=None, gt=0, lt=1)
    size: float | None = Field(default=None, gt=0)
    stop_loss: float | None = Field(default=None, gt=0, lt=1)
    take_profit: float | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _at_least_one(self) -> EditPendingOrderRequest:
        if (
            self.price is not None
            or self.size is not None
            or self.time_in_force is not None
            or self.expiration is not None
        ) and self.request_id is None:
            raise ValueError("request_id is required for an order replacement")
        if (
            self.price is None
            and self.size is None
            and self.stop_loss is None
            and self.take_profit is None
            and "trailing_stop" not in self.model_fields_set
            and self.time_in_force is None
            and self.expiration is None
            and self.stop_loss_enabled is None
            and self.take_profit_enabled is None
        ):
            raise ValueError("provide at least one of price, size, stop_loss, take_profit")
        return self
