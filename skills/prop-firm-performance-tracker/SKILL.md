---
name: prop-firm-performance-tracker
description: >
  Tracks progress of a prop firm evaluation: profit target reached and remaining, trading days completed by the
  firm's own definition, the deadline, consistency rules, win rate, average win and loss, profit factor,
  risk/reward, per-strategy results and daily and weekly PnL in the firm's trading day. Use it whenever the
  user asks "how far am I", "how much is left to pass", "how many trading days do I have", "am I on track",
  "how is the challenge going", wants statistics for a challenge or funded account, or asks whether their way
  of trading fits the risk budget. It reports progress without predicting or guaranteeing completion and never
  suggests taking more risk to finish sooner.
metadata:
  version: "1.0.0"
  system: SharpTrader Prop Firm Challenge Manager
---

# Challenge Performance Tracker

Show where the evaluation stands and how the trading behind it looks, in the firm's terms: its trading day,
its definition of a trading day, its target and its consistency rules. Keep two things apart: whether the
rules are being met, and how well the strategy performs. A profitable strategy can still fail a challenge on a
consistency rule; a compliant account can still be losing.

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

The rules profile (starting balance, target, minimum trading days, deadline or duration, consistency rules,
reset time and timezone, `challenge_started_at`) and the account's session(s).

## SharpTrader tools (read-only)

`get_order_history` (from `challenge_started_at`, with the session filter), `get_orders` (`state=open`),
`list_sessions`, `get_performance` (cross-check only), `get_flow_profile` (holding times).

## Workflow

1. `validate-profile`; note which progress rules are unverified.
2. Fetch the closed orders since the challenge started. If a call returns the row limit, page by `from`/`to`
   until the start is reached; set `complete_since_start` true only then.
3. Fetch open positions.
4. Build the state as `prop-firm-risk-guardian` does when balance and equity are needed.
5. Run `python3 scripts/propfirm_engine.py progress --profile P.json --history H.json --state S.json --now <localTime> --pretty`.
6. Cross-check the trade count and net profit against `get_performance` for the same period. A difference
   means the history is incomplete: say so.
7. Report.

## What the result contains

- **Profit target**: target, achieved on closed balance, achieved including floating PnL, remaining, percent.
  Firms confirm a target on closed balance with positions closed: an equity figure above target is not a pass.
- **Trading days**: counted in the firm's day by the profile's `definition`; completed, required, remaining.
- **Deadline**: from `evaluation_deadline`, or start date plus duration; "no time limit" when the firm says so.
- **Statistics**: trades, win rate, average win and loss, profit factor, risk/reward, expectancy, largest win
  and loss, maximum drawdown on closed balance (not the firm's drawdown), per strategy.
- **Daily and weekly PnL** by firm day.
- **Consistency**: each rule evaluated, with the profit total that would bring a single best day inside it.
- **Risk budget**: average and largest loss as a share of the daily allowance, how many average losses fit in
  it. Descriptive, not a forecast.
- **Pace illustration**: average net per trading day so far and the days that average would imply. Quote it
  only with its note: arithmetic on past results, not a prediction.

## What not to do

- No "you will pass in N days", no probability of success.
- No advice to raise size, widen stops or trade more often to reach the target sooner. If the pace is slow,
  say what the numbers show and leave the decision to the user.
- Do not use `get_performance period=today / week / month` for the firm's day: those follow SharpTrader's
  clock.
- Do not present `maxDrawdown` from SharpTrader or the closed-balance figure as the firm's drawdown.

## Validation before you answer

Balance source named; trading days counted on the firm's clock; unverified target or day rule flagged; history
completeness stated; performance and compliance in separate sections.

## Output

Header, then "Challenge progress" (target, days, deadline, consistency), "Rule compliance" (pointing to the
Risk Guardian and Settings Validator results if available), "Strategy performance" (statistics, per strategy,
daily and weekly PnL), "Could not check".

## When things go wrong

- No starting balance or target in the profile: progress is UNKNOWN; statistics can still be shown.
- The firm's day cannot be determined (no reset time or timezone): trading days are UNKNOWN; do not fall back
  to UTC days silently.
- Commissions and swaps all zero on a FIX session: net results may be overstated; say so.

## Example

"Target 10,000: 250 achieved on closed balance (2.5%), 9,750 remaining. Trading days: 3 of 4 (a day counts when
a trade is opened; firm day resets 00:00 Europe/Prague). No time limit. Consistency (best day at most 40% of
total profit): best day 500 is 200% of total profit 250, not met; it would be met at a total of 1,250.
Statistics: 4 trades, win rate 50%, profit factor 1.56, average win 350, average loss 225. Largest loss is 6%
of the daily allowance. These are past results, not a forecast."

## References

`references/risk-calculation-methods.md` (section 8) · `references/timezone-handling.md` ·
`references/rules-schema.md` · `references/mcp-tool-mapping.md` ·
`references/compliance-report-templates.md` · `references/examples/history.synthetic.json`
