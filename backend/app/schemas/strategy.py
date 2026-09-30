from __future__ import annotations

from pydantic import BaseModel


class StrategyConfigUpdate(BaseModel):
    config: dict[str, float | str]


class ScannerRunRequest(BaseModel):
    probabilities: dict[str, float]
    live: bool = False
    confirm: bool = False


class ManagedEnterRequest(BaseModel):
    confirm: bool = False
