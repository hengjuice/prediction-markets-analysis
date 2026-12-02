# Feature details

How each part of the console behaves. For setup and running, see the
[README](../README.md). For the underlying exchange API, see
[TRADER_GUIDE.md](TRADER_GUIDE.md).

- [Live trading switch](#live-trading-switch)
- [Order ticket](#order-ticket)
- [Duplicate-order protection](#duplicate-order-protection)
- [Position protection and automatic exits](#position-protection-and-automatic-exits)
- [Open orders, edits and cancellation](#open-orders-edits-and-cancellation)
- [Confirmed fills and accounting](#confirmed-fills-and-accounting)
- [Markets, prices and charts](#markets-prices-and-charts)
- [Risk controls](#risk-controls)
- [Performance and funding](#performance-and-funding)
- [Watchlist and alerts](#watchlist-and-alerts)
- [Market resolution](#market-resolution)
- [Private Polymarket feed](#private-polymarket-feed)
- [Reliability](#reliability)

## Live trading switch

- `LIVE_TRADING=1` in `backend/.env` allows orders, cancellations and automatic
  exits. Each order also needs your confirmation in the dashboard; the backend
  checks both.
- `LIVE_TRADING=0` makes the console read-only. Orders already resting on the
  exchange can still fill; turning live trading off does not cancel them.
- Balances, history, risk settings and tracking keep working either way.

## Order ticket

- Pick an outcome in **Markets**, then choose buy or sell, market or limit, and
  size in shares or dollars.
- Sells need shares you own. Holdings and shares already reserved by resting
  sell orders are rechecked right before sending.
- Dollar-sized limit orders: shares = dollars ÷ limit price, rounded down to six
  decimals. Buy value excludes fees. Market sells sized in dollars use the live
  best bid to estimate shares.
- Limit orders are **GTC** (until cancelled) or **GTD** (expires at a time you
  choose, at least one minute ahead). Market orders are **FOK** (fill in full
  immediately or cancel).
- Tickets show live best bid, best ask, last trade and spread. **Use bid** and
  **Use ask** copy a price into the limit field; refreshes never overwrite your
  limit. Live prices come from Polymarket's public WebSocket, with REST
  fallback.
- Market tickets show a depth-weighted price estimate, estimated fees and total
  cost, and default to a 3% slippage tolerance checked just before sending. The
  market-order API has no price bound, so prices can still move after that
  check; use a limit order for a hard price limit.
- Exchange price increments and minimum sizes are enforced before submission.
- Partial fills update the position as they arrive; a partial sell leaves the
  rest of the position open.

## Duplicate-order protection

- Every order, exit and replacement carries a `request_id`. The dashboard
  creates it and saves it in browser storage before sending, so browser storage
  must be available to trade.
- The backend saves the exact exchange request before sending it, with a stable
  `client_order_id`. A completed request returns its saved result instead of
  ordering again, even after a restart. Reusing an ID with different terms is
  rejected.
- If a response is lost, the order is marked **Checking order status** under
  **Order submissions** and is never resent automatically. **Check status** only
  reads; it never sends. If no exchange order ID came back, check open orders and
  trade history yourself.
- Automatic exits use the same protection: an uncertain exit pauses for
  verification, and only a definite rejection allows a new attempt.

## Position protection and automatic exits

- Buys and positions can have any combination of **stop-loss**, **take-profit**
  and **trailing stop**, each switched on or off independently. Fixed stop and
  target start on, using the trading defaults; the trailing stop starts off.
  Positions that carry a close-by time (set by the former team-bets strategy)
  also exit when that time passes.
- Stop-loss, take-profit and trailing stops are evaluated against the **best
  bid**, the price a market sell receives. If no fresh bid is available, the
  market price is used instead.
- A trailing stop starts at the first fresh bid seen after it is set, ratchets
  up with new highs, and triggers after the chosen percentage drop. The high
  survives restarts; changing or turning off the trail resets it.
- When an exit triggers, any resting exit order for that position is cancelled
  first, so only one exit is ever in flight.
- Exits are market sells (all-or-nothing). After **3 rejected attempts** for a
  position, the monitor sells what the order book can absorb and retries the
  remainder next cycle. The position shows the rejection count.
- These are app-managed, not exchange stop orders: the backend must be running
  with `LIVE_TRADING=1`. Network delays, price gaps or thin liquidity can delay
  an exit, and trigger levels are not guaranteed fill prices.
- Pending buy orders apply their protection once they fill. Topping up an open
  position keeps that position's existing settings.

## Open orders, edits and cancellation

- Open orders are reconciled with Trading Desk at startup and on every monitor
  cycle. An order missing from the exchange list is never assumed filled.
- Orders found on the exchange that this app didn't place are **unmanaged**:
  their fills don't create managed positions. Use **Track** on an unfilled
  unmanaged buy to add stop-loss and take-profit.
- Editing price, size or duration cancels the original, confirms the cancel,
  then places a replacement. The replacement loses queue priority. Leaving size
  unchanged follows whatever remained unfilled.
- **Cancel selected** cancels up to 100 chosen orders. **Cancel by market**
  cancels every order in one market (optionally one outcome), including orders
  placed outside this app. Results list each order as cancelled, filled, not
  cancelled or unconfirmed.

## Confirmed fills and accounting

- A background worker reads your full Trading Desk trade history, page by page,
  every minute and on **Sync fills**. It only reads; it never places or cancels
  orders.
- **Executions** shows each order's fills, average price, fees, net cash and
  slippage against the saved limit price or quote.
- Once a full history scan completes, confirmed fills replace estimated entry
  and exit prices on positions. Until then, estimated entries show `~`.
- **Closed positions** uses confirmed buy and sell cycles and shows gross and
  net (after recorded fees) profit and loss. Missing fees or incomplete history
  leave net PnL blank rather than guessing.
- Ambiguous maker fills are skipped unless they can be tied to a known order or
  to an account identity learned from your own unambiguous fills.
- Open-position PnL is gross (before fees). Deposits, withdrawals, transfers and
  redemptions are outside this ledger.

## Markets, prices and charts

- **Markets** uses Polymarket's public Gamma API: browse by volume, newest or
  ending soon, filter by category, liquidity, spread or end time, or search.
  Responses are cached for up to 15 seconds. No Trading Desk credentials are
  sent to Polymarket.
- Prices stream over Polymarket's public WebSocket (up to 200 outcomes per
  connection, batched every 200 ms), with order-book reads every 5 seconds for
  outcomes without recent updates. Prices older than 20 seconds are labelled.
- Displayed prices follow Polymarket's convention: midpoint when the spread is
  10¢ or less, otherwise last trade. One outcome's price is never derived from
  the other.
- Event details include a price-history chart (1H to All) from Polymarket's
  `/prices-history`, refreshed every 30 seconds.
- Markets without compatible order-book token IDs, or not accepting orders, are
  view-only.
- Open positions get live best-bid marks over the same public WebSocket, with
  green and red flashes on change (disabled if you prefer reduced motion).

## Risk controls

In the **Trading controls** panel:

- **Pause new buys** stops buys immediately; sells, cancels and monitoring
  continue.
- Optional limits, off until you enable them: order size, exposure per market
  and in total, open orders, daily realized loss (UTC), spread, slippage, and
  cash including fee headroom.
- Limits apply to manual orders and automatic exits. With limits on, slippage
  and spread checks can block an automatic exit in a thin market.
- Exposure counts managed entry cost plus outstanding buys, not the market value
  of every holding. These are app-level checks; other clients using the same
  wallet are not covered. Run only one backend per database.

## Performance and funding

- **Performance & funding** shows realized and unrealized PnL, fees, and
  results by source. Unrealized values use last-trade prices, not what the whole
  position could sell for.
- Record deposits (+) and withdrawals (−) in the funding journal with a unique
  reference. It's a manual record: it doesn't move money or change trading PnL.

## Watchlist and alerts

- Click the ☆ button next to an outcome in **Markets**, then set thresholds
  under **Watchlist**.
- Every 30 seconds the backend checks up to 50 watched outcomes for price above
  or below a level, wide spreads, thin displayed depth, and approaching end
  times. Alerts persist and re-arm after the condition clears.
- Alerts appear in the app only. They never place trades or send messages.

## Market resolution

- A separate worker checks open positions' markets every 5 seconds. A market
  counts as resolved only when it reports an explicit winner for the held
  outcome; a price near 0 or 1, or a passed end date, is not enough.
- Resolved positions close locally with the settlement value. This doesn't sell
  or redeem tokens.

## Private Polymarket feed

Optional. With matching Polymarket API keys in `backend/.env`
(`POLYMARKET_USER_STREAM_ENABLED=true` plus key, secret and passphrase), the
backend listens to your private order and trade events and refreshes fills and
orders immediately. The keys must belong to the same wallet Trading Desk uses;
the Trading Desk login token is not a substitute. Events only trigger the normal
REST checks, which keep running if the feed is off or fails. **Trading controls → System
status** shows whether the feed is configured, connected and receiving events.

## Reliability

- Read requests retry network errors and 429/502/503/504 responses up to twice
  with backoff. Order placements and cancels are never retried automatically.
- The monitor and each worker log failures and retry on their own schedule; one
  failing doesn't stop the others.
- **Trading controls → System status** shows the feed, fill sync, outstanding orders and
  unresolved submissions.
- The start script refuses to start a second copy over ports already in use.
