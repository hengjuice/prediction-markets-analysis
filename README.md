# Polymarket Trading Console

A web dashboard for trading Polymarket prediction markets through the
[Trading Desk API](docs/TRADER_GUIDE.md). You can:

- browse and search markets, with live prices and price history
- place market and limit orders, and edit or cancel them
- protect positions with automatic stop-loss, take-profit, trailing-stop and
  time exits
- review confirmed fills, profit and loss, and portfolio value over time

> [!WARNING]
> Orders use real money. Nothing is sent to the exchange unless
> `LIVE_TRADING=1` is set in `backend/.env`, **and** you confirm each order in
> the dashboard. Automatic exits also need `LIVE_TRADING=1`, and the backend
> must keep running for them to work.

## Contents

- [How it fits together](#how-it-fits-together)
- [Setup](#setup)
- [Running the console](#running-the-console)
- [Settings](#settings)
- [Using the dashboard](#using-the-dashboard)
- [Maintenance](#maintenance)
- [Development](#development)
- [Troubleshooting](#troubleshooting)

## How it fits together

### Architecture

The dashboard runs in your browser and talks only to the backend. The backend
holds your credentials, places orders through the Trading Desk API, stores
everything in a local SQLite database, and reads public market data straight
from Polymarket.

```mermaid
flowchart LR
    UI["React dashboard<br/>localhost:5173"]

    subgraph BE["FastAPI backend · port 8000"]
        API["REST API<br/>and WebSockets"]
        SVC["Services<br/>orders · accounting · risk limits"]
        MON["Position monitor<br/>automatic exits"]
        WRK["Background workers<br/>fills · resolutions · live prices · alerts"]
    end

    DB[("SQLite database")]
    TD["Trading Desk API<br/>orders · balances · fills"]
    PM["Polymarket<br/>market discovery · live prices"]

    UI <-->|REST + WebSocket| API
    API --> SVC
    MON --> SVC
    SVC --> TD
    SVC --> DB
    WRK --> DB
    WRK --> TD
    WRK --> PM
    API --> PM
```

| Part | Where | What it does |
| --- | --- | --- |
| Dashboard | `frontend/` | React + Vite app. Shows positions, orders, markets, history and settings. |
| Backend | `backend/app/` | FastAPI service. Validates and places orders, runs the monitor and workers. |
| Database | `backend/trading_console.sqlite3` | Positions, orders, fills, settings and logs. Migrated with Alembic. |
| Trading Desk API | external | The only route to your account: orders, balances and trade history. |
| Polymarket | external | Public market search, price history and live price streams. No credentials. |

### Placing an order

Every order gets a request ID that is saved before anything is sent, so a
retry after a dropped connection can never place the order twice.

```mermaid
sequenceDiagram
    actor You
    participant UI as Dashboard
    participant BE as Backend
    participant DB as SQLite
    participant TD as Trading Desk API

    You->>UI: Fill in the order ticket and confirm
    UI->>UI: Save a request ID in the browser
    UI->>BE: Submit order with request ID
    BE->>BE: Check LIVE_TRADING, holdings and risk limits
    BE->>DB: Save the exact request before sending
    BE->>TD: Place order
    TD-->>BE: Accepted (or rejected)
    BE->>DB: Record the position or pending order
    BE-->>UI: Result shown in the dashboard
```

### Automatic exits

The position monitor repeats this cycle every few seconds (5 by default):

```mermaid
flowchart TD
    A["Reconcile open orders<br/>with Trading Desk"] --> B["Price every open position<br/>at the best bid, in parallel"]
    B --> C{"Exit trigger hit?<br/>stop-loss · take-profit<br/>trailing stop · time"}
    C -->|No| F["Send snapshot to dashboard"]
    C -->|Yes| L{"LIVE_TRADING=1?"}
    L -->|No| P["Show: exit paused"] --> F
    L -->|Yes| D["Cancel any resting exit order"]
    D --> E{"3 or more rejected<br/>attempts already?"}
    E -->|No| G["Market sell everything<br/>all-or-nothing"]
    E -->|Yes| H["Sell what the order book<br/>can absorb now"]
    G --> F
    H --> F
    F --> W["Wait for next cycle"] --> A
```

Triggers use the best bid because that is what a market sell actually
receives. If a full-size sell keeps being rejected (for example, a thin order
book), the monitor switches to selling whatever it can and retries the rest on
the next cycle.

## Setup

These steps are for Windows. Run every command in **PowerShell** (not WSL),
starting from the repository folder (the one containing this README).

### 1. Install the prerequisites

- [uv](https://docs.astral.sh/uv/) (manages Python; it downloads Python 3.14
  for you)
- [Node.js LTS](https://nodejs.org/), which includes npm

### 2. Install the dependencies

```powershell
uv venv --python 3.14 .venv
uv pip install --python .venv\Scripts\python.exe -r backend\requirements-dev.txt
cd frontend; npm.cmd ci; cd ..
```

### 3. Add your Trading Desk credentials

```powershell
Copy-Item backend\.env.example backend\.env
notepad backend\.env
```

Fill in `USER_EMAIL` and `USER_PASSWORD`. Leave `LIVE_TRADING=0` until you
have checked that everything works; see [Settings](#settings) for the rest.
`.env` is ignored by Git, so your credentials stay on this machine.

### 4. Create the database

```powershell
cd backend
..\.venv\Scripts\python.exe -m alembic upgrade head
cd ..
```

This is safe to rerun. Run it again after pulling new changes.

## Running the console

### Option A: one command

```powershell
.\scripts\start-app.ps1
```

This installs any missing dependencies, applies database migrations, and starts
the backend and dashboard in the background. Open
**[http://localhost:5173](http://localhost:5173)**. Logs are written to
`.runtime\`. To stop:

```powershell
.\scripts\stop-app.ps1
```

The script listens on all network interfaces, so other devices on your network
can reach the dashboard. Use option B if you want it reachable from this
computer only.

### Option B: two terminals

Terminal 1, the backend:

```powershell
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Wait for `Application startup complete`. Startup checks positions and trade
history with Trading Desk, so it can take a few minutes.

Terminal 2, the dashboard:

```powershell
cd frontend
npm.cmd run dev -- --port 5173 --strictPort
```

Open **[http://localhost:5173](http://localhost:5173)**. Press `Ctrl+C` in each
terminal to stop. Backend code changes need a restart; dashboard changes reload
automatically.

## Settings

All settings live in `backend/.env`.

| Setting | Required | Meaning |
| --- | --- | --- |
| `BASE_URL` | yes | Trading Desk API address. |
| `USER_EMAIL`, `USER_PASSWORD` | yes | Your Trading Desk login. |
| `LIVE_TRADING` | yes | `1` allows real orders, cancels and automatic exits. `0` is read-only. |
| `DATABASE_URL` | no | Defaults to `backend/trading_console.sqlite3`. |
| `CORS_ORIGINS` | no | Browser addresses allowed to call the backend. Default `["http://localhost:5173"]`. Add your LAN address here if you open the dashboard from another device. |
| `POLYMARKET_USER_STREAM_ENABLED` and `POLYMARKET_API_KEY` / `_SECRET` / `_PASSPHRASE` | no | Optional private Polymarket feed that speeds up fill detection. The keys must belong to the same wallet Trading Desk uses. |

In the dashboard, the **Trading defaults** panel sets the order ticket's
default amount, stop-loss and take-profit, and how often the position monitor
runs. The **Trading controls** panel has optional risk limits and a switch to
pause new buys.

## Using the dashboard

The dashboard is a dockable workspace built with
[Dockview](https://github.com/dockview/dockview). Every view is a panel: drag a
tab to split, stack or float it, drag the gaps between panels to resize them,
and close what you don't need. Your arrangement is saved in the browser and
restored on the next visit.

- **Layout** buttons in the toolbar (Trading, Markets, Review, Settings)
  replace the current arrangement with a preset.
- **Panels** opens any panel, or brings an open one to the front.
- Orders that still need review stay in a strip above the workspace, whichever
  panels are open.

| Panel | What you'll find |
| --- | --- |
| Account, Portfolio | Balance, allowances, portfolio value and performance over time. |
| Positions, Open orders | Open positions (with stop/target controls) and pending limit orders. |
| Markets | Polymarket search and categories, live prices, price charts, and the order ticket. |
| Watchlist | Outcomes you follow, with price, spread, liquidity and end-time alerts. |
| Closed positions, Executions, Performance, Submissions | Completed positions, confirmed fills, performance and funding, and order submissions. |
| Trading controls, Trading defaults, Run history | Risk controls, system status, default stake and protection, and run history. |

For how each feature behaves (order sizing, duplicate-order protection,
accounting rules, live prices, alerts), see [docs/FEATURES.md](docs/FEATURES.md).

## Maintenance

**Back up the database** (from `backend`):

```powershell
..\.venv\Scripts\python.exe -m app.backup_database
```

Backups go to `backups\`, include an integrity check, never overwrite an
existing file, and do not include `.env`. To restore: stop the console, keep a
copy of the current database, copy the backup to the `DATABASE_URL` path, run
`alembic upgrade head`, and start again.

**After pulling changes:** reinstall dependencies (setup step 2), run
`alembic upgrade head` (step 4), and restart. Your database and `.env` are kept.

## Development

### Project layout

```
backend/
  app/
    api/        REST and WebSocket routes
    services/   order submission, accounting, risk limits, market data
    monitor/    position monitor and background workers
    clients/    Trading Desk API client
    db/         SQLAlchemy models
  alembic/      database migrations
  tests/        pytest suite
frontend/
  src/
    api/        typed backend client
    components/ tables, order ticket, modals
    hooks/      live data (WebSockets, quotes)
    pages/      Dashboard shell (toolbar, dock, modals)
    workspace/  Dockview panels, presets and theme
  tests/        node:test suite
docs/           Trading Desk API guide, Postman collection, feature details
scripts/        start/stop helpers
```

### Checks

```powershell
cd backend
..\.venv\Scripts\python.exe -m ruff format .
..\.venv\Scripts\python.exe -m ruff check .
..\.venv\Scripts\python.exe -m pytest -q
cd ..\frontend
npm.cmd run lint
npm.cmd test
npm.cmd run build
```

GitHub Actions ([ci.yml](.github/workflows/ci.yml)) runs the same checks on
every push to `main` and on pull requests. Backend dependencies in
`backend/requirements.txt` are pinned; to upgrade one, change its version,
reinstall and rerun the checks.

## Troubleshooting

| Problem | Fix |
| --- | --- |
| `Port 8000 is already in use` (or 5173) | Another copy is running. Use `.\scripts\stop-app.ps1`, or close the other terminal. |
| Dashboard shows "Failed to reach backend" | Check the backend is running and printed `Application startup complete`. With option A, read `.runtime\backend-error.log`. |
| Dashboard works on this PC but not from another device | Add that device's dashboard address to `CORS_ORIGINS`, and allow ports 5173 and 8000 through the firewall. |
| Orders are rejected with `403` | Live trading is off (`LIVE_TRADING=0`), or Trading Desk hasn't finished setting up your account. Log in again if credentials expired. |
| A position shows "Exit rejected" | The market sell was refused, often for lack of liquidity. The monitor retries automatically, and after 3 rejections sells what it can. Enabled risk limits (slippage, spread) can also block exits. |
| Positions show "Exit paused" | `LIVE_TRADING=0`, so automatic exits are off. |
