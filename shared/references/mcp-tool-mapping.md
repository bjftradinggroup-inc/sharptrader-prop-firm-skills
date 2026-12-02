# SharpTrader MCP tool mapping and capability matrix

Inspected live on 2026-12-02 against SharpTrader 1.0.0 (host clock UTC). Tool names are the server's own;
your client adds a prefix (for example `mcp__SharpTrader__get_overview` or
`mcp__remote-devices__SharpTrader__get_overview`). Load them by name before the first call.

**Re-check before relying on this file:** call `get_overview` and read `allowed`. A newer SharpTrader build
may add tools. Never assume a tool that is not in your tool list.

## Contents
1. Read tools and what they really return
2. Observed quirks that change the calculations
3. What each skill reads
4. Gaps: what MCP cannot tell you, and the fallback
5. Proposed minimal read-only extensions
6. Write tools: listed so you never call them by accident

## 1. Read tools (permission group `read`)

| Tool | Parameters | What it returns (fields used here) |
|---|---|---|
| `get_overview` | none | `version`, `localTime` (ISO with offset: **the clock every SharpTrader time setting uses**), `timeZone` (Windows display name, not IANA), `allowed {read, control, settings, closePositions, nonToxicOrders}`, `news {events, enabled, inWindowNow, strategiesUsingNewsFilter}`, short `sessions[]`, `strategies[]` |
| `list_sessions` | none | per session: `name`, `quoteConnection`/`tradeConnection` (FIX, ITCH, BJF_FEED ...), `quoteStatus`, `tradeStatus`, `lastTick`, `accountCurrency`, `openOrders`, `avgExecutionMsOpen/Close`, `avgSlippageOpen/Close` (points), `initialEquity`, `initialEquitySince`, `equity`, `balance` |
| `list_strategies` | none | `id`, `label`, `type`, `status` (Running/Stopped), `tradingEnabled`, `autorun`, `sessions` (text), `allConnected`, `errors`, `openOrders`, `pnl`, `equityManager {enabled, units, maxProfit, maxLoss, initialEquity, currentEquity, currentPnL}` |
| `get_strategy_settings` | `strategy` (id or label) | `general[] {name, type, writable, value}`; `instrumentLists[]` |
| `get_strategy_instruments` | `strategy`, optional `collection`, `instrument`, `live` | `collections[].rows[] {index, symbol, values{...}}`, nested lists (e.g. `TradingIntervals`), with `live=true` also `CurrSpreadSlow1`, `CurrSpreadFast`, `CurrBid1`, `CurrAsk1` |
| `get_orders` | `state` = open / closed / rejected / pending; optional `session`, `strategy`, `symbol`, `limit` (max 1000) | `session`, `strategy`, `ticket`, `symbol`, `side`, `type`, `status`, `volume`, `openTime`, `openPrice`, `requestedPrice`, `profit`, `commission`, `swap`, `comment`, `manual`, `virtual`; open orders also `hiddenStopLoss`, `hiddenTakeProfit`; rejected orders carry the broker's reason in `comment` |
| `get_order_history` | optional `from`, `to`, `session`, `strategy`, `limit` (max 5000) | closed orders, newest close first: the fields above plus `closeTime`, `closePrice`, `executionMsClose`, `slippageClose` |
| `get_performance` | `period` = all / today / last3days / week / month, or `from`/`to`; optional `session`, `strategy` | `trades`, `wins`, `losses`, `winRatePercent`, `netProfit`, `grossProfit`, `grossLoss`, `commission`, `profitFactor`, `averageWin`, `averageLoss`, `largestWin`, `largestLoss`, `maxDrawdown`, `bySymbol[]`, `firstClose`, `lastClose` |
| `get_flow_profile` | optional `session`, `symbol`, `period` or `from`/`to` | per account: `holdSeconds {p10, median, p90, mean}`, `heldUnderPercent {10s, 60s, 5min, 1h}`, `opensByHour[24]`, `activeDays`, `tradesPerActiveDay`, split by strategies / manual |
| `get_news` | optional `upcoming_only` | `options {before, before_unit, after, after_unit, include_high/medium/low, symbols_filter, ...}`, `eventCount`, `enabledCount`, `events[]`, `inWindowNow[]`, `strategiesUsingNewsFilter[]` |
| `get_strategy_log` | `strategy`, optional `contains`, `from`, `to`, `limit` | text lines: order opens/closes, "initial virtual SL=... and TP=... applied", "Hidden StopLoss ... was trigged", "Strategy stopped" |
| `get_session_log` | `session`, `connection` = quotes / trading, optional `contains`, `from`, `to`, `limit` | raw connection lines (FIX messages). They contain account identifiers: never copy them into reports |
| `get_journal` | optional `contains`, `limit` | program events, errors, logged MCP calls |
| `list_non_toxic_orders` | optional `state`, `plan`, `limit` | used here for two facts only: `limits.sessions[].volumeUnits` (how a session counts volume) and `sessionsWithBrokerStopLoss` (which sessions can place a real stop at the broker) |
| `list_indicators`, `get_indicator_values` | see tool | indicator values on a session's candles (e.g. ATR as volatility context for a stop distance) |

Time parameters (`from`, `to`) are SharpTrader local time unless you give an offset. **Always pass an explicit
offset** (`2026-12-02T23:00:00+00:00`).

## 2. Observed quirks that change the calculations

- **Balance and equity are `0.0` on FIX sessions** (and on feed sessions); on a disconnected session the two
  fields are absent. `0.0` here means *not reported*, never an empty account. Convert it to "missing" before any
  calculation. `initialEquity` is `0.0` too unless the user set it in SharpTrader.
- **`accountCurrency` is empty on FIX sessions.** Take the currency from the rules profile.
- **Stops are hidden.** Strategy stops and take-profits are "virtual": SharpTrader watches the price and closes
  the position itself. `hiddenStopLoss` is not an order at the broker. It works only while SharpTrader is up,
  the session is connected **and the strategy is Running**. `stop_strategy` documents: positions "stay open but
  are no longer managed". On the inspected FIX session `sessionsWithBrokerStopLoss` was empty.
- **Hidden stops slip.** Real example from the strategy log: stop at 3665.72 triggered at 3666.09 and filled at
  3666.30, a 2.08 loss against 1.50 planned. This is why every worst case carries a buffer.
- **A stopped strategy freezes what it shows.** With the strategy stopped, the open position's `profit` in
  `get_orders` and the `live` bid/ask in `get_strategy_instruments` stayed at their values from the moment of the
  stop (0.35 at 20:31 and again at 21:13 UTC) while the one-minute close moved four dollars, through the hidden
  take-profit, which did not execute. For such positions take a fresh price from `get_indicator_values`
  (`timeframe=M1`, `indicator=SMA`, `parameters={"SMAperiod": 1}`: the newest `close`), recompute the floating
  PnL yourself and say it is recomputed.
- **`commission` and `swap` were `0.0` on every FIX order.** A balance rebuilt from orders can therefore be
  higher than the firm's.
- **Volume units depend on the session.** On FIX sessions volume is in units ("a currency pair: 100000 = 1 lot;
  gold: ounces, 100 = 1 lot" per the server's own limits text); strategy `Lots` fields use the same units there.
  Contract size for other symbols is not exposed: when you cannot convert to lots, say so (UNKNOWN).
- **`StopLoss` / `TakeProfit` / `TrailingStep` are in points**; a point is `10^-Digits`. Loss at the stop in the
  quote currency = `StopLoss x 10^-Digits x units`.
- **`get_orders state=pending` is not a list of resting limit/stop orders.** It means "sent, waiting for the
  broker". On the inspected FIX session it returned 122 entries with one position open, including close legs of
  positions already closed. Cross-check with `state=open` and `get_order_history`; do not report those as
  pending orders at the broker.
- **`get_performance.maxDrawdown` is built from closed orders.** It is not equity drawdown and not the firm's
  figure. `period=week` starts Monday 00:00 and `month` on the 1st, both on SharpTrader's clock, not the firm's
  trading day.
- **`get_news` is empty until someone loads it.** It holds this week's Forex Factory events only. Loading it is
  `refresh_news`, a write tool that replaces the list strategies use.
- **News filter semantics.** `UseNewsFilter=true` with `NewsAction=1` blocks new trades in the window;
  `NewsAction=0` trades *only* in the window. The filter never closes positions and never stops an exit.
- **Time-of-day settings (`TimeToStartTrade`, `TimeToStopTrade`, `CloseTime`, `TradingIntervals`) are on the
  SharpTrader host clock** and `00:00:00`-`00:00:00` means "no restriction".
- **Read calls were not seen in `get_journal`**; state-changing calls are logged with the caller's address.

## 3. What each skill reads

| Skill | Tools |
|---|---|
| prop-firm-rules-analyzer | none from SharpTrader (web sources); `list_sessions` only to link a profile to a session name |
| prop-firm-settings-validator | `get_overview`, `list_sessions`, `list_strategies`, `get_strategy_settings`, `get_strategy_instruments`, `get_news`, `get_flow_profile`, `list_non_toxic_orders` (units and broker-stop facts) |
| prop-firm-risk-guardian | `get_overview`, `list_sessions`, `list_strategies`, `get_orders` (open), `get_order_history`, `get_strategy_instruments` (`live=true` for prices) |
| prop-firm-session-guardian | `get_overview`, `list_sessions`, `list_strategies`, `get_orders` (open, pending), `get_news`, `get_strategy_settings` |
| prop-firm-trade-preflight | `get_overview`, `list_sessions`, `get_orders` (open), `get_order_history`, `get_news`, `get_strategy_instruments` (`live=true`) |
| prop-firm-performance-tracker | `get_order_history`, `get_performance`, `get_orders` (open), `list_sessions`, `get_flow_profile` |
| prop-firm-compliance-reporter | everything above, read-only |
| prop-firm-violation-alerts | `get_overview`, `list_sessions`, `list_strategies`, `get_orders` (open, rejected), `get_news`, `get_journal`, `get_strategy_log`, `get_session_log` |

## 4. Capability matrix: need, tool, gap, fallback

| Need | Tool | Coverage | Fallback when missing |
|---|---|---|---|
| List accounts | `list_sessions` | PARTIAL: session names, not account numbers | Link each profile to a session name (`sharptrader_sessions`) |
| List strategies / status | `list_strategies`, `get_overview` | FULL | - |
| Strategy settings | `get_strategy_settings`, `get_strategy_instruments` | FULL for what the windows show | - |
| Balance / equity | `list_sessions` | **PARTIAL: 0.0 on FIX sessions** | Rebuild from starting balance + `get_order_history` + open PnL (`derive-state`), flagged DERIVED; or the user enters the firm dashboard figures |
| Open positions | `get_orders state=open` | FULL, incl. hidden SL/TP | - |
| Pending orders at the broker | `get_orders state=pending` | **PARTIAL: wrong semantics** | Ask the user / platform; report UNKNOWN |
| Trading history | `get_order_history`, `get_performance`, `get_flow_profile` | FULL for orders in SharpTrader's database (max 5000 per call) | Page by `from`/`to` |
| Trading-session times, holidays | none | **MISSING** | Firm or broker documentation, entered in the profile |
| Economic calendar | `get_news` | PARTIAL: this week, only after a refresh | Ask the user to load it; otherwise UNKNOWN |
| Execution logs | `get_strategy_log`, `get_session_log`, `get_journal` | FULL | - |
| Server time | `get_overview.localTime` | PARTIAL: SharpTrader host clock, not the broker's server time | Profile states the firm's timezone explicitly |
| Risk parameters | `equityManager*`, `EnableEquityControl`, `MaxEquityLoss*`, `EquityLowBarrrier`, `StopLoss`, `Lots*`, `MaxConsecutiveLoseOrders` | PARTIAL: per strategy, not the firm's method | Risk Guardian monitoring |
| Margin, leverage, contract size | none | **MISSING** | Platform figures entered by the user |
| Equity peak / day-start equity | none | **MISSING** | Snapshots kept by `state-update`; firm dashboard values |

## 5. Proposed minimal read-only extensions

Each is read-only and removes an UNKNOWN from the list above. Nothing here is installed or assumed.

1. `get_account_info(session)`: balance, equity, margin used/free, margin level, leverage, currency, broker server time; `null` where the connection type cannot supply a field (never `0.0`).
2. `get_symbol_info(session, symbol)`: contract size, tick size and value, min/max/step volume, quote currency, swap, trading sessions.
3. `get_pending_orders(session)`: resting limit/stop orders at the broker with price, volume, expiry.
4. `get_equity_history(session, from, to, interval)`: min / max / last equity and balance per interval. This alone makes intraday trailing drawdown and day-start equity exact.
5. `get_news(from, to)`: more than the current week, event times with explicit offsets.
6. Open orders: add `brokerStopLoss` / `brokerTakeProfit` beside the hidden ones.
7. `get_guard_status()`: for a native account-level drawdown guard evaluated inside SharpTrader on every tick. Only this gives true continuous monitoring; a chat scheduler cannot run every minute.

## 6. Write tools: never without explicit approval

Default mode is READ-ONLY (see `safety-and-execution-rules.md`). These change something:

| Group (`allowed`) | Tools | Note |
|---|---|---|
| control | `connect_session`, `connect_all_sessions`, `disconnect_session`, `disconnect_all_sessions`, `start_strategy`, `start_all_strategies`, `stop_strategy`, `stop_all_strategies`, `set_strategy_trading` | Stopping a strategy leaves its positions open and unmanaged. `set_strategy_trading false` stops new entries while the strategy keeps managing open positions: it is the safer way to "suspend new entries" |
| settings | `update_strategy_settings`, `update_strategy_instruments`, `update_news_settings`, `update_news_events`, `refresh_news`, `create_strategy`, `clone_strategy` | `refresh_news` replaces the event list strategies use |
| closePositions | `close_strategy_positions`, `close_non_toxic_positions` | Market closes, not reversible |
| nonToxicOrders | `send_non_toxic_orders`, `cancel_non_toxic_orders`, `modify_non_toxic_trailing` | **Out of scope for this system.** These orders exist to change how an account's flow looks. They are not a compliance control and must never be used to make trading look different to a prop firm |
