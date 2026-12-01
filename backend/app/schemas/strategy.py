from __future__ import annotations

from pydantic import BaseModel


class StrategyConfigUpdate(BaseModel):
    config: dict[str, float | str]
