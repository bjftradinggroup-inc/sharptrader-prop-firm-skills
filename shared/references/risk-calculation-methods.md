# Risk calculation methods

Use the firm's own method from the profile. A generic "balance minus x%" is wrong for most firms: the daily
reference, what is measured and when the day starts all differ. The engine implements the variants below;
`python3 scripts/propfirm_engine.py risk --profile P.json --state S.json --pretty`.

## 1. Build the account state (`state.json`)

| Field | Source | Notes |
|---|---|---|
| `as_of` | `get_overview.localTime` | keep the offset |
| `balance`, `equity` | `list_sessions` | **`0.0` on a FIX or feed session, or absent = not reported: use `null`** |
| `equity_source` | you | `broker_reported`, `firm_dashboard` (user typed the firm's figures), or `reconstructed` |
| `floating_pnl` | sum of `get_orders state=open` `profit` (+commission+swap) for the account's sessions | |
| `day_start_balance` | `derive-state`, or rolling state | balance at the firm's last reset |
| `day_start_equity` | rolling state only | cannot be rebuilt afterwards |
| `hwm.equity_intraday`, `.eod_balance`, `.eod_equity`, `.closed_balance` | `derive-state` + rolling state | see section 4 |
| `firm_reported.daily_loss_floor`, `.max_loss_floor` | user, from the firm dashboard | authoritative when present |
| `account_status` | user / firm dashboard | active, breached, ... |
| `open_positions[]` | `get_orders state=open` + `list_strategies` | fields in section 5 |
| `margin {used, free, level_percent}` | user, from the platform | not exposed by MCP |
| `data_gaps[]` | you | every value you could not obtain |

**When the broker does not report equity** (FIX): run
`derive-state --profile P.json --history H.json --open O.json --now <localTime>`, where `H.json` is
`{"complete_since_start": true|false, "closed_orders": [rows of get_order_history from challenge_started_at]}`
and `O.json` is the open-order rows. It returns a state marked `reconstructed`. Set `complete_since_start` true
only if the history really starts at the challenge start and was not cut at the 5000-row limit.

Equity source order of trust: firm dashboard figures typed by the user, then broker-reported, then
reconstructed. Say which one you used in every output.

## 2. Daily loss

```
limit   = amount                      if unit = currency
        = amount% x base              base named by daily_loss_limit.percent_of
floor   = reference - limit           reference named by daily_loss_method.reference
measure = equity or balance           daily_loss_method.measured_on
remaining = measure - floor           consumed% = (reference - measure) / limit x 100, never below 0
breach  = measure <= floor            ("below" only if the firm says so)
```

| `reference` | Meaning | Needs |
|---|---|---|
| `day_start_balance` | balance at the last reset | history or snapshot |
| `day_start_equity` | equity at the last reset | **snapshot at the reset** |
| `day_start_higher_of_balance_equity` | the larger of the two at the reset | **snapshot at the reset** |
| `starting_balance` | fixed for the whole challenge | profile |

The day starts at `daily_reset_time` in `daily_reset_timezone` (see `timezone-handling.md`), not at midnight
UTC and not on SharpTrader's clock. `get_performance period=today` uses SharpTrader's clock: do not use it for
the firm's daily figure.

## 3. Overall loss

| `drawdown_type` | Floor |
|---|---|
| `static` | `starting_balance - limit` |
| `trailing_intraday_equity` | highest equity ever seen, including unrealised peaks, minus limit |
| `trailing_eod_balance` | highest balance at a daily reset, minus limit |
| `trailing_eod_equity` | highest equity at a daily reset, minus limit |
| `trailing_closed_balance` | highest balance after any closed trade, minus limit |

`trailing_lock`: with `at_starting_balance` the floor stops rising at the starting balance; with
`at_starting_balance_plus` at starting balance + offset. The engine reports `trailing_locked`.

## 4. Peaks and day-start values: what can and cannot be known

- `closed_balance` and `eod_balance` peaks **can** be rebuilt from closed orders (`derive-state`).
- The **intraday equity peak** and **day-start equity** exist only if someone looked at that moment. From closed
  orders the engine gives a *lower bound* and marks `floor_is_lower_bound`: the true floor may be higher, the
  true remaining allowance smaller. A lower bound with low usage is reported UNKNOWN, not INFO.
- Fix: (a) ask the user for the floor shown on the firm's dashboard and pass it as `firm_reported`; (b) keep the
  rolling state: after every check run `state-update --rolling R.json --snapshot S.json --profile P.json`; it
  stores the peaks it has seen and the balance/equity at the first snapshot after each reset
  (`exact: true` only if that snapshot came within 10 minutes of the reset). Merge them into the next state:
  `hwm.equity_intraday = max(derived lower bound, rolling equity_intraday_observed)`.
- Peaks between two snapshots are still unseen. Hourly checks cannot make intraday trailing exact.

## 5. Open risk: what happens if every stop executes

Per open position supply:

| Field | How |
|---|---|
| `id`, `symbol`, `strategy`, `open_time`, `volume`, `volume_lots` | `get_orders`; lots only when the unit is known |
| `floating_pnl` | `profit` (+commission+swap). If the position's strategy is Stopped, `profit` is frozen: recompute from a fresh price (`mcp-tool-mapping.md` section 2) and add the data gap `floating_pnl_recomputed` |
| `stop_price`, `stop_kind` | `hiddenStopLoss` gives `hidden`; a stop at the broker gives `broker`; none gives `none` |
| `strategy_status`, `session_connected` | `list_strategies`, `list_sessions` |
| `pnl_at_stop` | `(stop - open) x units` for a BUY, `(open - stop) x units` for a SELL, when the quote currency is the account currency. Other pairs need a conversion rate: without it leave `null` and add a data gap |
| `stop_slippage_estimate` | session `avgSlippageClose` points `x 10^-Digits x units` |

A stop is **effective** only if it sits at the broker, or it is hidden *and* its strategy is Running *and* the
session is connected. Otherwise the position is **unbounded**: the engine lists it, sets HIGH RISK and refuses
to give a "remaining allowable risk" figure.

```
additional_loss   = sum over effective stops of max(0, floating_pnl - pnl_at_stop) + slippage estimates
projected         = measure - additional_loss
internal buffer   = max(fixed, 5% of the limit)            (spread widening, commissions, swaps, slippage)
room_left         = projected - buffer - floor             per limit; the smaller one binds
could_breach      = room_left <= 0
remaining_allowable_new_risk = max(0, smallest room_left)  only when every position is bounded
```

`open_risk.by_strategy` names the strategy that carries the exposure; `by_symbol` shows concentration.

## 6. Internal monitoring thresholds (not prop firm rules)

| Allowance consumed | Alert | Recommendation |
|---|---|---|
| 50% | WARNING | first notice |
| 70% | WARNING | reduce new exposure |
| 85% | HIGH RISK | suspend new entries |
| 95% | CRITICAL | suspend entries, review every open position now |
| at the floor | CRITICAL | check the firm dashboard; the firm's calculation decides |

Always label these as internal when you show them. Override with `--config` (keys in `DEFAULT_CONFIG`).

## 7. When the answer is UNKNOWN

- A needed input is missing: the block lists `missing`. Never substitute zero.
- A rule is not VERIFIED: numbers are `provisional` and an INFO result is shown as UNKNOWN.
- Equity is reconstructed: numbers stand, `confidence` is REDUCED, and a data-quality warning is raised.
- An error from the engine (exit code 2) is not a pass.

## 8. Progress, trading days, consistency

`progress --profile P.json --history H.json [--state S.json]` gives target progress, trading days counted in
the **firm's** day by the firm's definition, daily and weekly PnL, win rate, profit factor, risk/reward,
per-strategy figures, consistency rules, and how past losses compare with the daily allowance. Its
`pace_illustration` is arithmetic on past results, never a completion forecast: say so when you quote it.
