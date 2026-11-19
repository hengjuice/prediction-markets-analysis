# Moreton Trading Console

Moreton is a prediction-market trading bot and dashboard built on the Trading
Desk API (see [`docs/TRADER_GUIDE.md`](docs/TRADER_GUIDE.md)). It manages positions with
stop-loss/take-profit, places and edits limit orders, and displays positions,
orders, and portfolio values in a web UI.

## Start the application on Windows

Use **Windows PowerShell**, not a WSL terminal. The commands below use the
single Windows Python environment at the repository root (`.venv`). No
activation script is needed.

If you have already completed setup, open two PowerShell terminals in the
repository root (the folder containing this README).

**Terminal 1 — backend:**

```powershell
cd backend
..\.venv\Scripts\python.exe -m alembic upgrade head
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Wait until the backend prints `Application startup complete`. Startup checks
positions and trade history with the Trading Desk API, so it can take a few
minutes.

**Terminal 2 — dashboard:**

```powershell
cd frontend
npm.cmd run dev -- --port 5173 --strictPort
```

Open **[http://localhost:5173](http://localhost:5173)**. Leave both terminals
open while using the application. Press `Ctrl+C` in each terminal to stop it.
If either port is already in use, stop the existing application instance first.

Use `localhost` for the dashboard URL to match the backend's default allowed
browser origin. The dashboard connects to the backend at `127.0.0.1:8000`.

## First-time setup on Windows

Prerequisites: **uv** and a current **Node.js LTS** installation, including npm.
The Windows setup has been verified with Python 3.14. uv can download that
Python version if it is not already installed. Run these commands from the
repository root.

```powershell
uv venv --python 3.14 .venv
uv pip install --python .venv\Scripts\python.exe -r backend\requirements-dev.txt

cd frontend
npm.cmd ci
cd ..
```

If `backend\.env` does not exist, create it:

```powershell
Copy-Item backend\.env.example backend\.env
```

Edit it and enter your Trading Desk credentials:

```powershell
notepad backend\.env
```

```dotenv
BASE_URL=https://alphasignal-dev.moretoncp.com
USER_EMAIL=your-email
USER_PASSWORD=your-password
LIVE_TRADING=0
DATABASE_URL=sqlite+aiosqlite:///./trading_console.sqlite3
```

Keep your existing `.env` when reinstalling. Then follow the startup steps above.
Use this `.venv` for Windows only; WSL needs its own separate Linux environment.

## Trading behavior

Manual order placement requires both `LIVE_TRADING=1` and explicit request
confirmation. Leave it at `0` to disable manual order placement.

`LIVE_TRADING=0` also blocks automatic exits and exchange order cancellation.
Existing resting exchange orders can still fill; disabling the app's live
trading setting does not cancel them. Balance refresh and local tracking/risk
settings remain available.

### Exchange orders and limit validation

- Open orders are reconciled from Trading Desk at startup and each monitor cycle.
- Newly discovered orders appear as `unmanaged`; their fills do not create
  automatically managed positions. This choice is retained across restarts.
- Choose **Track** on an unfilled unmanaged buy order to review and confirm its
  stop-loss and take-profit settings. Partially filled buys and external sell
  orders remain unmanaged. A token with an existing managed position or entry
  order cannot be adopted through this control.
- Limit-order dialogs display exchange price increments and minimum sizes when
  supplied. Invalid prices and sizes are rejected before submission. An invalid
  replacement is rejected before cancelling the original order.
- A sync warning indicates that previously known orders are being displayed;
  a missing order in the exchange list alone is never treated as a fill.

## Layout

- `backend/` — FastAPI service, order execution, background position monitor,
  database migrations, and REST/WebSocket API.
- `frontend/` — React + Vite dashboard with positions, orders, market browser,
  portfolio values, and strategy settings.
- `docs/` — Trading Desk API guide and Postman collection.
- `scripts/` — PowerShell start/stop helpers.
- `legacy/` — original standalone CLI scripts and notebook, superseded by
  `backend/` and retained for reference. They have their own
  `legacy/requirements.txt` and are not used by the console.

## Checks

From the repository root:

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

GitHub Actions (`.github/workflows/ci.yml`) runs the same checks on every push
to `main` and on pull requests.

Backend dependencies in `backend/requirements.txt` are pinned to exact
versions. To upgrade one, change its version, reinstall, and rerun the checks.

## Operational notes

- Backend code changes require a manual restart to take effect.
- `alembic upgrade head` is safe to rerun and applies pending database migrations.
- Stopping or restarting the backend pauses automatic position monitoring.
- The database and `.env` are separate from `.venv`; rebuilding the Python
  environment does not reset your positions, history, or credentials.


## Manual order ticket

Select a market outcome in **Buy / Sell**, then choose Buy or Sell, Market or
Limit, and sizing in shares or dollars. Sells require owned shares; the app
rechecks holdings and resting sell reservations before submission.

For dollar-sized limits, shares = dollar amount / limit price, rounded down
to six decimals. Buy order value excludes fees. Sell dollars mean target gross
proceeds at the limit price. Price improvement and fees can change the final
amount. Market sells sized in dollars use the live best bid to estimate shares.

Partial fills update managed position sizes incrementally. A partial sell
does not close the remaining position. The Open Orders table shows filled size.
After pulling these changes, run `alembic upgrade head` from `backend` before
starting the backend to add the persisted cumulative-fill field.


Limit-order tickets, exits, and order edits show live best bid, best ask,
last trade, and spread. Prices refresh immediately on opening and then three
seconds after each request completes. **Use bid** and **Use ask** copy a live
price into the limit field; refreshes never overwrite your chosen limit.
Failed refreshes are marked and retried automatically. This uses Trading Desk
HTTP reads, not an upstream exchange WebSocket.


## Cancellation controls and connection status

Use the Open Orders checkboxes and **Cancel selected** to review and cancel up
to 100 orders at a time. **Cancel by market** lets you select one condition
(market), optionally narrowed to one outcome. Market cancellation applies to
all matching exchange orders, including orders placed outside this app.

Both actions require live trading and an explicit confirmation. Results show
each order's final state separately: cancelled, filled, not cancelled, or
unconfirmed. Newly observed fills are applied before position sizes change.
Unknown fill states remain open locally for later reconciliation; cancellation
does not undo completed trades or close held positions.

The **Trading Desk** connection indicator checks the upstream public health
endpoint every ten seconds after the previous check completes, with a five-second
timeout. It shows availability and response time independently of the dashboard
WebSocket. This health check does not verify trading credentials or onboarding.


## Duplicate-order protection

New manual orders, position exits, and price/size replacements require a unique
`request_id`. The dashboard generates and saves it before sending a request.
Use the same ID and identical terms when retrying an API request. Reusing an ID
with different terms is rejected. Completed submissions return their saved
result without placing another order, including after a backend restart.

The backend persists the exact exchange request before sending it, using a
stable `client_order_id`. Interrupted or uncertain submissions are not resent.
The dashboard shows **Checking order status** and a reference under **Order
submissions**. **Check status** only reads saved/exchange state; it never sends
an order. If the exchange response was lost without an order ID, manually
verify open orders and trade history; automatic recovery of those uncertain
outcomes still requires manual review when no exchange order ID was returned.
The fill history does not clear an uncertain submission by guessing from its
token, size, or timing.

This protection covers the manual Buy/Sell ticket, position exits, order
replacements, live strategy runs, and automatic exits. Live strategy API calls
also require a request ID; orders within one run receive distinct stable child
IDs. Automatic exits keep one saved identity across monitor cycles and pause
for verification after an uncertain response. A definitively rejected exit may
make a new attempt on a later cycle. Re-entering a closed position resets its
automatic-exit identity. Browser storage must be available to submit manual
orders, including over LAN HTTP. Run `alembic upgrade head` in `backend` before
starting after this update.


## Confirmed executions and accounting

Run `..\.venv\Scripts\python.exe -m alembic upgrade head` from `backend`
before starting after this update. Existing data is retained. Restart the
backend to start the new history worker, then refresh the dashboard.

**Confirmed executions** fetches the account's full available Trading Desk trade
history in the background. It follows every page, saves the cursor between
pages, deduplicates fills, and retries failed reads without losing cached data.
It runs independently of position monitoring, checks again every minute, and
also runs when live trading is disabled. **Sync fills** requests an earlier
read-only refresh. It never places, cancels, or resubmits an exchange order.

Expand an order to see individual confirmed maker/taker fills. The summary shows
filled shares, weighted average execution price, gross notional, reported fees,
and signed net cash. Saved limit prices and new market-order estimates provide
the reference for slippage; a positive percentage means a worse fill. Older
orders without a saved quote show an unavailable reference. Reported net cash
is not the same as exchange available balance.

The panel shows scan progress, errors, and skipped records. An ambiguous maker
trade is skipped unless its maker leg can be identified by a known order ID or
an account identity learned from an unambiguous maker fill. It never uses a
taker's total quantity as this account's maker fill. Records may acquire fee
data on a later scan. Missing or estimated fees remain unavailable, rather than
being treated as zero. Fees allocated across multiple owned maker legs are
labelled `allocated` in fill details.

Open Orders distinguishes exchange-reported matched size from confirmed shares
and average fill price. Confirmed fills correct managed position entry costs
only after a complete scan, with known acquisitions and matching remaining
share counts. Until then, an estimated entry carries `~`. Open-position PnL is
gross, before fees. Price-based exit thresholds continue to use entry price;
they do not include fees. Syncing external fills does not enable automatic exits
for unrelated holdings. Terminal historical orders are not replayed as new
position purchases during backfill.

Order History uses confirmed buy/sell cycles and distinguishes gross PnL from
net PnL after recorded trading fees. Incomplete acquisition history or missing
fees leaves net PnL unavailable. Mixed buy/sell timestamps within one second
are labelled uncertain and cannot overwrite managed position costs. Resolved
holdings show settlement entitlement only when an explicit winner is available;
this is not a fabricated sell fill or proof of redemption. Transfers, deposits,
redemption costs, and other non-trade cash movements are outside this ledger.
An upstream trade history that omits these movements cannot establish the cost
basis of transferred-in holdings.


## Starting and stopping on Windows

From PowerShell in the repository folder:

```powershell
.\scripts\start-app.ps1
```

Prerequisites: UV, Node.js/npm, and a configured `backend/.env` (as described
above). The script installs backend dependencies into the root `.venv`, installs
frontend dependencies if missing, applies migrations, and starts both services
without extra terminal windows. Open http://localhost:5173. It refuses to start
over an existing listener on port 8000 or 5173. Logs are in `.runtime`.

```powershell
.\scripts\stop-app.ps1
```

The stop helper only stops the process IDs and start times recorded by the start
helper. It does not stop a separately launched development server. Backend
changes require a restart with this launcher; frontend development changes reload.
Browsers use the page's hostname for backend HTTP/WebSocket connections, so LAN
clients no longer depend on a hardcoded computer IP. Your firewall and backend
`CORS_ORIGINS` must allow the frontend address you actually use.

## Enhancements: execution, streaming, controls, reporting and alerts

### Step 3 — execution previews

Market tickets and exits show depth-weighted average prices, filled shares,
estimated taker fees and total debit/net proceeds. Buy amounts are gross cash
notional; sell amounts are shares. Missing fee data remains unavailable. Limit
tickets show maker/taker fee scenarios at the chosen limit price; these are
estimates, not guaranteed final costs. Preview timestamps and stale-data warnings
are visible. Market tickets and exits default to a 3% **pre-submit** slippage
tolerance, which you can change. The server fetches fresh depth/fees before the
exchange write. The Trading Desk market-order API exposes no price-bound field:
prices can move after this check. Use a limit order for a signed price boundary.

### Step 4 — upstream WebSockets

Live limit prices use Polymarket's public market WebSocket through the backend,
with heartbeats, disconnect handling, exponential reconnect and REST fallback.
Subscriptions are scoped to the open outcome and are closed with the ticket.
Events for other tokens, older timestamps, and stale data are ignored. These
streams supplement the existing browser/backend position WebSocket.

Private order/trade streaming is implemented but disabled until matching CLOB
credentials are configured **only on the backend**:

```dotenv
POLYMARKET_USER_STREAM_ENABLED=true
POLYMARKET_API_KEY=...
POLYMARKET_API_SECRET=...
POLYMARKET_API_PASSPHRASE=...
```

These must belong to the same Polymarket wallet/account used by Trading Desk.
The Trading Desk login JWT is not a substitute. This repo's Trading Desk guide
does not document a credential-export or private WebSocket endpoint; the app
does not invent one or provision a new wallet. System status distinguishes an
unconfigured feed, an unverified connected feed, and actual received events.
Private events wake REST order/fill reconciliation and never directly invent
fills or fees. Reconnection also triggers reconciliation. REST polling stays
active when credentials are absent or a stream fails.

### Step 5 — order management

Order status checks include confirmed shares and average fill price when an
exact exchange order ID is available. Open Orders separates matched and confirmed
quantities. Existing cancel/replace reconciliation, durable submission IDs,
partial-fill accounting and bulk cancellation remain in use. A stream event or
similar-looking trade never clears an uncertain submission or authorizes a
resend. Lost responses without an exchange order ID still need manual review.

### Step 6 — risk controls

Open **Trading controls** to pause new buys immediately or enable the shared
execution/risk policy. Limits start disabled, with no invented financial caps;
choose values and save before enabling. The policy is persisted in the database.
It covers this app's manual, strategy and automatic-exit submission paths.
Cancellations remain available; pausing buys allows sells and monitoring to
continue. Enabled checks include buy size, market exposure across outcomes, managed total
exposure, outstanding orders, daily realized loss (UTC), spread, slippage and
cash including fee headroom. Unknown daily cost basis/fees fail closed when a
daily-loss limit is enabled. Slippage checks apply to sells too; an enabled
policy can therefore reject an automatic exit when liquidity is poor.

Exposure is based on managed entry cost plus local outstanding buy commitments,
not the current mark-to-market value of every external holding. Accepted
strategy children reserve capacity conservatively until local records catch up.
Market caps require known condition IDs and reserve unlinked children conservatively.
Unresolved submissions block further buys when checks are enabled. These are
application-level controls, not account-wide exchange limits; other trading
clients can change the wallet outside this app. One backend process per database
is required for the in-process submission serialization.

### Step 7 — performance and funding

**Performance and funding** shows gross/net realized PnL including partial sells,
estimated gross unrealized PnL, recorded fees, acquisition-strategy results and
submission-source activity. Mixed or incomplete acquisition cycles are explicitly
unattributed. Unrealized values use last-trade marks, not executable liquidation
quotes. Up to 30 open outcome marks are fetched per report; a larger or partially
unavailable set leaves the aggregate unavailable.

Record external deposits (+) and withdrawals (-) in the funding journal with a
unique reference and UTC timestamp. The journal does not transfer funds or
change trading PnL; repeated identical references are idempotent. It is manual,
not an automatic wallet-history import. Transfers/redemptions and funding-adjusted
time-weighted returns are not inferred from trading records.

### Step 8 — discovery and alerts

Market search adds minimum liquidity, maximum spread and ending-soon filters.
They apply to the returned search batch, excluding missing metadata when needed.
Use **Watch** on an outcome, then edit thresholds in **Watchlist and alerts**.
The backend checks at most 50 watched outcomes every 30 seconds for above/below
prices, wide spreads, low per-side displayed dollar depth, and approaching market
end times (when a condition ID/end date is available). Alerts persist in the
database and rearm after the condition clears. They are in-app alerts only and
do not submit trades or send email/messages. Failed reads retain prior trigger
state. End times are scheduled metadata, not a guarantee of settlement time.

### Step 9 — strategy execution

Manual and strategy submissions pass through the same durable request identity
and enabled policy checks immediately before the exchange write. Scanner edge
calculations use fee rate/exponent and skip unknown fee data. Strategy runs do
not automatically start from watch alerts. A partially accepted run remains
guarded against replay; it never blindly retries already accepted children.

### Step 10 — operations

**System status** shows account-stream state, fill-sync state, outstanding orders
and unresolved submissions. GET requests retry transport errors and 429/502/503/
504 responses at most twice, with bounded backoff/Retry-After handling. Exchange
writes are never automatically retried. Monitoring/watch failures are logged and
retried independently. Startup/stop helpers prevent duplicate local listeners.

Create a consistent SQLite backup (including an integrity check) from `backend`:

```powershell
..\.venv\Scripts\python.exe -m app.backup_database
```

Backups go to `backups` and never overwrite an existing file. They do not include
`.env` credentials. To restore, stop both services, preserve the current database,
copy a selected backup to the database path configured in `.env`, then run
`alembic upgrade head` before restarting. No automatic restore is performed.

Stream protocol reference: https://github.com/Polymarket/agent-skills/blob/main/websocket.md
Fee and execution contract: this repository's `docs/TRADER_GUIDE.md`.


Open positions are checked for resolution by an independent worker every five
seconds after the preceding check completes, with up to four concurrent reads
and a four-second timeout per market. A closed market needs an explicit winner
and a matching outcome token; a price near 0/1 or an elapsed end date is not
enough. Confirmed resolutions close the local row and notify the browser
immediately. This does not sell or redeem tokens. Upstream resolution delays
or failed reads can still delay detection; the worker retries automatically.


## Polymarket market discovery

The Markets workspace uses Polymarket's public Gamma API through `/api/discovery`.
It calls `/events` for paginated active-event browsing, `/public-search` for
paginated event search, and `/events/{id}` for event details and rules. Categories
use Gamma tag filters instead of inferred keywords. Browse by 24-hour volume,
total volume, newest, or upcoming end date. Search uses Polymarket's relevance
ordering. Public responses are cached for up to 15 seconds with bounded retries.
No Trading Desk credential is sent to Polymarket.

Cards group markets under actual event IDs, show percentage probabilities and
outcome prices in cents, and offer an event detail view with all open markets.
Each ticket retains its specific condition ID and outcome token. Display prices
are indicative; order preview, balance checks, fees, and execution still use your
existing Trading Desk connection. Markets that lack compatible CLOB token IDs,
use a V2 position-ID format, or are not accepting orders are view-only. The app
does not substitute a position ID for a token ID. The existing `/api/markets`
route is retained for compatibility, but the Markets tab no longer calls it.


### Price history in market details

Click an event title or Details in Markets to view its historical-price chart.
Select the specific market and outcome, then choose 1H, 6H, 1D, 1W, 1M or All.
Use View chart beside an event market to select its series. Hover, touch, or use
arrow keys on the chart to inspect sampled prices and local timestamps.

History comes directly from Polymarket CLOB `/prices-history`, through the
read-only `/api/discovery/history/{token_id}` backend route. It refreshes every
30 seconds while details are open. Both outcomes use their own actual token
history, rather than deriving a No series from Yes. Missing, unsupported or
empty history is shown explicitly; no historical prices are fabricated.
The fixed 0–100% axis represents outcome price/probability, not portfolio PnL.
Available sampling differs by range and is displayed below the chart.


## Live positions and order protection

Open Positions uses one shared Polymarket public market WebSocket for all held
outcome tokens. Best-bid marks and gross profit/return refresh independently of
the slower account, fill and market-metadata checks. Updates are coalesced every
200 ms; end-to-end latency still depends on Polymarket, your network and browser.
New holdings subscriptions are checked every two seconds. Reconnecting browsers
receive the last position snapshot immediately, followed by cached fresh prices.
Marks, gross PnL, returns and displayed quote cells flash green on increases and
red on decreases. Reduced-motion preferences disable animation. Gross PnL excludes
fees. Best-bid marks estimate sell-side value and do not guarantee an executable
price for the entire position. The stream does not alter holdings or fill status.
Stale/out-of-order prices are rejected; ordinary monitoring remains the fallback.

Limit tickets support GTC (until cancelled) and GTD (exchange-managed expiry).
Choose expiry in your local time, more than one minute ahead. Market orders use
FOK (fill in full immediately or cancel). Open Orders displays duration/expiry.
Editing price, size or duration cancels and verifies the original order before
submitting a replacement. Untouched size follows the remaining quantity confirmed
after cancellation, including fills that arrive while editing. Changed size is
the desired quantity for the new order. Save progress comes from durable
submission records; the table updates after confirmation rather than waiting for
the next monitor cycle. Replacement loses the original order's queue priority.

New buys, managed open entry orders and existing positions can optionally use a
trailing stop in addition to fixed stop-loss/take-profit. Enter risk settings as
percentages. A 5% trail starts at the first fresh owned-token best bid observed by
the monitor, ratchets upward and triggers after a 5% drop from its observed peak.
Peaks persist across restarts. Changing/disabling a trail resets its peak; saving
the same setting retains it. For existing positions, expand Stop / Target and
leave Trailing % blank to disable it. Pending-order protection applies after fills.

Trailing and fixed stops are app-managed, not native exchange stop orders. Keep
the backend running with LIVE_TRADING=1. Trailing stops run on the monitor cadence using
fresh token-specific order-book bids, not on every displayed tick; network delays,
gaps and insufficient liquidity can delay or prevent execution. The first active
protection trigger wins and a resting exit is cancelled/verified before a market
exit. Displayed trigger levels are not guaranteed fill prices. Existing positions
are not given a trailing stop automatically.


### Optional order protection

Buy tickets have independent Stop-loss, Take-profit and Trailing stop-loss
checkboxes. Uncheck any protection to disable that automatic price exit; you
can select only a trailing stop, any combination, or no price protection.
Disabled fields are not required. Fixed stop-loss and take-profit start checked
using the configured defaults; trailing stop starts unchecked. Existing positions
and pending orders retain their current protection settings after upgrading.
The same switches are available under Protection after fill when editing a
managed entry order, and under Stop / Target for existing positions. Disabled
fixed settings display as Off. A pending order's settings are applied when it
creates a position; topping up an already open position retains that position's
existing fixed protection, which you can adjust in Open Positions.


### Live prices in Markets

Market cards and the displayed rows in event details subscribe to the public
Polymarket market WebSocket in groups of up to 200 outcome tokens. Changes are
batched every 200 ms. Both outcomes keep their own token and current price.
The page uses public CLOB batch order-book reads immediately and every five
seconds for outcomes without a recent stream update. These are market-data
reads; they use no trading credentials and cannot place an order.

Displayed marks follow Polymarket's midpoint convention for spreads up to 10¢,
otherwise the last trade. A missing usable quote is shown as unavailable; the
app never derives one outcome from the other. Quote source and time are in
price tooltips. Initial Gamma estimates and prices older than 20 seconds are
labelled explicitly, rather than presenting them as live.

Event lists/details refresh every 15 seconds, on return to Markets and when the
window regains focus. Background refresh retains the current layout, search,
page, chart and filters. Prices and metadata pause while the workspace or browser
tab is hidden and refresh when visible again. Refresh now requests an immediate
refresh. A new order ticket receives the latest displayed outcome price; its
execution preview still checks the book separately.

Public API references: https://docs.polymarket.com/market-data/prices-order-books
and https://docs.polymarket.com/market-data/realtime-data .
