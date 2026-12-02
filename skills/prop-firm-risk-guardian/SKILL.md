---
name: prop-firm-risk-guardian
description: >
  Calculates how much of a prop firm's daily and overall loss allowance (static or trailing) is used and what
  remains, with the firm's own drawdown method, and shows what happens if every open stop executes. Use it
  whenever the user asks about drawdown, daily loss, remaining risk, "how much can I still lose", whether open
  positions could breach a limit, which strategy carries the exposure, or wants the account's risk checked on
  a challenge or funded account, and before any exposure is added. It warns and recommends; it never closes
  positions or stops strategies on its own.
metadata:
  version: "1.0.0"
  system: SharpTrader Prop Firm Challenge Manager
---

# Prop Firm Risk Guardian

Tell the user where the account stands against the firm's loss limits, early enough to act. Use the firm's
method exactly: which balance or equity the daily loss is measured from, whether floating PnL counts, when the
day resets, and whether the overall limit trails. A generic formula gives a comfortable but wrong number.

<!-- ground-rules:start -->
## Ground rules (identical in all eight prop-firm skills)

1. **Read-only.** Call only SharpTrader read tools. A tool that connects, starts, stops, closes, sends, cancels, refreshes or updates needs the user's explicit instruction for that exact action (`references/safety-and-execution-rules.md`).
2. **Rules come from the profile.** Work from the verified rules profile of this account and phase (`references/rules-schema.md`). If there is no profile, or a rule you need is not VERIFIED, say so and hand over to `prop-firm-rules-analyzer`. Never fill in a "usual" rule or reuse another firm's.
3. **Missing data is UNKNOWN.** A failed call, an empty list or a `0.0` balance on a FIX session is a gap with a reason, never zero and never "fine" (`references/mcp-tool-mapping.md`).
4. **Calculate with the engine.** `python3 scripts/propfirm_engine.py <command> --help` gives the same numbers in every skill. If code cannot run here, follow the formulas in the references by hand and say the figures were worked manually.
5. **Say what you read and when.** Take "now" from `get_overview.localTime`, name the equity source, and never call a one-off check "monitoring".
6. **No workarounds.** Never suggest a way to hide, disguise or get around a firm's rule. A prohibited strategy stays prohibited whatever the settings.
<!-- ground-rules:end -->

## Inputs

The rules profile; the account's SharpTrader session(s); optionally figures from the firm's dashboard
(balance, equity, daily and overall loss floors) and the rolling state from earlier runs.

## SharpTrader tools (read-only)

`get_overview`, `list_sessions`, `list_strategies`, `get_orders` (`state=open`), `get_order_history`,
`get_strategy_instruments` (`live=true`, for current prices and spread).

## Workflow

1. `validate-profile`. If a loss rule is not VERIFIED, continue but mark every figure provisional.
2. Read `get_overview` (time), `list_sessions`, `list_strategies`, `get_orders state=open` for the session.
3. **Decide the equity source** (`references/risk-calculation-methods.md` section 1):
   - the user gave the firm dashboard figures: use them, `equity_source: firm_dashboard`;
   - `list_sessions` reports a real balance and equity: `broker_reported`;
   - `0.0` or absent (FIX sessions): fetch `get_order_history` from `challenge_started_at` and run
     `derive-state`; the result is `reconstructed`. Without a starting balance in the profile there is nothing
     to rebuild: report UNKNOWN.
4. Build each open position's risk fields (section 5 of the same reference): `floating_pnl`, `stop_price`,
   `stop_kind`, `strategy_status`, `session_connected`, `pnl_at_stop`, `stop_slippage_estimate`. A hidden stop
   on a strategy that is not Running does not count as a stop.
5. Merge the rolling state if you have it: day-start balance and equity, observed peaks.
6. Run `python3 scripts/propfirm_engine.py risk --profile P.json --state S.json --pretty`.
7. If storage is available, `state-update` with this snapshot so the next run knows the peaks and day-start
   values.
8. Report. Do nothing else.

## What to do at each level (internal thresholds, not firm rules)

| Allowance consumed | Say |
|---|---|
| 50% | first warning |
| 70% | recommend reducing new exposure |
| 85% | recommend suspending new entries |
| 95% or a floor reached | recommend suspending entries and reviewing every open position now; the firm's dashboard decides |

When risk approaches a limit, the answer always contains: the warning, the strategy causing the exposure
(`open_risk.by_strategy`), the remaining allowable risk, the recommendation on new exposure, whether open
positions could cause a breach (`projection.open_positions_could_breach`), and whether to suspend entries.
Suspending or closing is the user's decision and needs an explicit instruction; if they give it, follow
`references/safety-and-execution-rules.md` (stopping a strategy leaves its positions unmanaged; pausing
entries is `set_strategy_trading false`).

## Validation before you answer

- The floor shown matches the profile's method; if the user's dashboard figure differs, show both and use the
  firm's.
- No input was `0.0` from a session that does not report equity.
- Trailing floors built from history are labelled lower bounds.
- Buffers for spread widening, commissions, swaps and slippage are included and named as internal.
- The time of the data and the equity source are stated.

## Output

Header (`references/compliance-report-templates.md`), then:

| Limit | Method | Reference | Floor | Now | Remaining | Used | Level |
|---|---|---|---|---|---|---|---|

Open exposure: positions, floating PnL, loss if all effective stops execute, positions with no effective stop,
exposure by strategy and by symbol, margin (or UNKNOWN). Then recommendations, "could not check", and the
sentence that nothing was changed.

## When things go wrong

- Equity missing and no starting balance: both limits UNKNOWN; ask for the starting balance or dashboard figures.
- History may be cut (5000 rows) or commissions are all zero: keep the gap in the output; the real balance can
  be lower than rebuilt.
- The engine exits with an error: it is not a pass. Fix the input and run again.

## Example

"Daily loss (5% of initial balance from the day-start balance, measured on equity): floor 96,200, equity
96,950, remaining 750, 85% used: HIGH RISK. Exposure is carried by strategy lock_a (2 positions, 420 more if
both stops execute). After stops and the internal buffer 80 would remain. Recommend suspending new entries.
Equity is rebuilt from orders because the session reports none; commissions are not reported, so the real
figure may be lower. Nothing was changed."

## References

`references/risk-calculation-methods.md` · `references/mcp-tool-mapping.md` · `references/timezone-handling.md` ·
`references/rules-schema.md` · `references/safety-and-execution-rules.md` ·
`references/examples/state.synthetic.json` · `references/examples/history.synthetic.json`
