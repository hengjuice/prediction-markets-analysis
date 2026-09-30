from __future__ import annotations

from pydantic import BaseModel


class KillSwitchRequest(BaseModel):
    confirm: bool = False
    close_positions: bool = False
