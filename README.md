# Moreton Trading Console

Moreton is a trading console for prediction markets, including platforms such
as Kalshi and Polymarket.

A Polymarket trading bot and dashboard, built on top of the Trading Desk API
(see [`TRADER_GUIDE.md`](TRADER_GUIDE.md)). It manages positions with
stop-loss/take-profit, places and edits limit orders, and shows live
positions/orders/portfolio in a web UI.

## Layout

- `backend/` — FastAPI service: order execution, the position-monitoring
  loop, and the REST/WebSocket API the frontend talks to.
- `frontend/` — React + Vite dashboard (Open Positions, Open Orders, Order
  History, market browser, strategy config).
- `managed_team_bets.py`, `sports_betting_bot.py`, `tomorrows_team_bets.py`,
  `trading_desk_client.py` — the original standalone CLI scripts this project
  grew out of. Superseded by `backend/`, kept for reference.

## Prerequisites

- Python 3.11+ and Node 18+.
- A shared virtualenv at the repo root (`.venv/`) — both the CLI scripts and
  `backend/` use it.

## Setup

```powershell
# from the repo root
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt

cd frontend
npm install
cd ..
```

Copy `backend\.env.example` to `backend\.env` and fill in your Trading Desk
credentials:

```
BASE_URL=https://alphasignal-dev.moretoncp.com
USER_EMAIL=your-email
USER_PASSWORD=your-password
LIVE_TRADING=0
DATABASE_URL=sqlite+aiosqlite:///./trading_console.sqlite3
```

`LIVE_TRADING` is a hard gate: leave it at `0` to run against the API
read-only (any order-placing endpoint is rejected server-side); set it to `1`
only when you intend to place real orders with real money.

## Running

Start the backend first — the frontend connects to it immediately on load.

**Backend** (from the repo root):

```powershell
.venv\Scripts\Activate.ps1
cd backend
python -m alembic upgrade head   # applies any pending schema migrations
python -m uvicorn app.main:app --port 8000
```

**Frontend** (separate terminal):

```powershell
cd frontend
npm run dev
```

Open the URL Vite prints (`http://localhost:5173` by default). The frontend
expects the backend at `http://127.0.0.1:8000` — see `frontend/src/api/client.ts`
and `frontend/src/hooks/usePositionsSocket.ts` if you need to point it
elsewhere.

## Operational notes

- **The backend has no auto-reload.** Any backend code change needs a
  manual restart (`Ctrl+C`, then rerun the `uvicorn` command) to take
  effect — it will otherwise keep serving the old code indefinitely with no
  warning.
- **`alembic upgrade head` is safe to rerun** — it's a no-op if the schema
  is already current. Run it whenever you pull backend changes that touch
  `backend/app/db/models.py`.
- A restart briefly pauses position monitoring (stop-loss/take-profit
  checks) for the few seconds it takes to come back up — avoid restarting
  with `LIVE_TRADING=1` and open positions unless you've weighed that gap.
- Startup runs a reconciliation pass against the exchange (checks every
  open position's market status, and — if none are open — rebuilds any
  untracked positions from trade history). This can take longer than a
  normal restart if you've traded many distinct markets.
