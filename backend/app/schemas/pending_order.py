from __future__ import annotations

from pydantic import BaseModel, Field, model_validator


class EditPendingOrderRequest(BaseModel):
    confirm: bool = False
    price: float | None = Field(default=None, gt=0, lt=1)
    size: float | None = Field(default=None, gt=0)
    stop_loss: float | None = Field(default=None, gt=0, lt=1)
    take_profit: float | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _at_least_one(self) -> "EditPendingOrderRequest":
        if self.price is None and self.size is None and self.stop_loss is None and self.take_profit is None:
            raise ValueError("provide at least one of price, size, stop_loss, take_profit")
        return self
