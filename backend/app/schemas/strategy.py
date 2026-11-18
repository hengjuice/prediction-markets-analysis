from __future__ import annotations

from pydantic import BaseModel, Field, FiniteFloat, model_validator


class StrategyConfigUpdate(BaseModel):
    config: dict[str, float | str]


class ScannerRunRequest(BaseModel):
    request_id: str | None = Field(default=None, min_length=8, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    probabilities: dict[str, FiniteFloat]
    live: bool = False
    confirm: bool = False


    @model_validator(mode="after")
    def _live_identity(self):
        if self.live and self.request_id is None:
            raise ValueError("request_id is required for a live scanner run")
        return self


class ManagedEnterRequest(BaseModel):
    request_id: str = Field(min_length=8, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    confirm: bool = False
