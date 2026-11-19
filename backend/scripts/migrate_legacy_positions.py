"""One-off import of the legacy PositionStore sqlite3 DB into the new
SQLAlchemy-backed positions table.

Usage (from backend/):
    python -m scripts.migrate_legacy_positions ../managed_positions.sqlite3
"""

from __future__ import annotations

import asyncio
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db.base import session_factory  # noqa: E402
from app.db.models import Position as PositionRow  # noqa: E402


async def migrate(legacy_db_path: str) -> None:
    """Run `alembic upgrade head` in backend/ first — this script assumes the
    schema already exists."""
    legacy = sqlite3.connect(legacy_db_path)
    rows = legacy.execute(
        "SELECT token_id, team, question, entry_price, shares, status, updated_at FROM positions"
    ).fetchall()
    legacy.close()

    async with session_factory() as session:
        imported = 0
        for token_id, team, question, entry_price, shares, status, _updated_at in rows:
            session.add(
                PositionRow(
                    token_id=token_id,
                    strategy="managed_team_bets",
                    team=team,
                    question=question,
                    entry_price=entry_price,
                    shares=shares,
                    status=status,
                )
            )
            imported += 1
        await session.commit()
    print(f"Imported {imported} position(s) from {legacy_db_path}")


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "../managed_positions.sqlite3"
    asyncio.run(migrate(path))
