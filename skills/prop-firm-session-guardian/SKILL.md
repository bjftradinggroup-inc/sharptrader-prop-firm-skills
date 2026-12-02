---
name: prop-firm-session-guardian
description: >
  Checks trading-session, overnight, weekend, mandatory-close and news-event rules of a prop firm challenge
  against the clock and the open positions, and warns before a deadline or a restricted window. Use it before
  the trading session, during it, before the close, on Fridays, before scheduled news, after a deadline to
  confirm positions were closed, and whenever the user asks "do I have to close before the weekend", "can I
  hold over the news", "what time is the deadline", "is trading allowed now" or wants session checks scheduled.
  It never assumes a weekend ban or a universal Friday time: it applies only the selected challenge's rules.
metadata:
  version: "1.0.0"
  system: SharpTrader Prop Firm Challenge Manager
---

# Trading Session & Weekend Guardian

Time rules are breached by an hour, not by a strategy: a deadline stated in the firm's timezone, a setting on
SharpTrader's clock, a clock change in between. This skill puts every deadline on all three clocks, lists the
positions and orders each one affects, and warns early enough for a person to act.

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

The rules profile and the account's session(s). Which check: pre-session, in-session, pre-close, Friday,
post-deadline, or "what applies now".

## SharpTrader tools (read-only)

`get_overview`, `list_sessions`, `list_strategies`, `get_orders` (`state=open`, `state=pending`), `get_news`,
`get_strategy_settings` (schedule and news-filter settings).

## Workflow: every check starts the same way

1. `get_overview`: `localTime` with its offset.
2. `get_orders state=open` for the session; give each position `symbol`, `asset_class`, `open_time`,
   `strategy`. Pending orders: read `state=pending` but apply the caveat in `references/mcp-tool-mapping.md`.
3. `python3 scripts/propfirm_engine.py deadlines --profile P.json --now <localTime> --sharptrader-offset <offset> --state S.json`
4. `get_news`, then `news-check --profile P.json --events E.json --now <localTime> --symbols <symbols>`
   (`E.json` shape: `references/examples/news-events.synthetic.json`). An empty calendar is UNKNOWN.

## The checks

**Before the trading session**
- account status and both connections of the session; strategies Running or Stopped, error counters;
- remaining daily loss allowance (run or quote `prop-firm-risk-guardian`);
- open positions carried in, each with its stop and whether that stop is effective;
- permitted instruments against the enabled instrument rows;
- today's news events and the restricted windows in firm time and SharpTrader time;
- session rules for today (windows, closures, a clock change);
- strategy settings that matter today (news filter, trading window, close time).

**During the session**
- is "now" inside a blocked window or outside an allowed one;
- positions approaching a prohibited holding period (`WARN_60`, `WARN_15`);
- upcoming market closures the profile records;
- news windows open or within 30 minutes, with the positions they touch.

**Before the session closes**
- positions that must be closed and pending orders that must be cancelled, by deadline;
- swap / rollover restrictions the profile records;
- warn early enough to act; state the time left;
- after the deadline, read the open orders again and confirm the result.

**Friday weekend protection** (`references/weekend-restrictions.md`)
- all open positions and pending orders;
- which may stay open (rule `applies_to`, `exceptions`);
- the exact deadline in UTC, firm time and SharpTrader time, with clock changes accounted for;
- warnings at 60 and 15 minutes;
- verification after the deadline: all closed, or the tickets still open (CRITICAL).

If the profile allows weekend holding, say so and stop: there is no deadline to enforce. If it prohibits it
without a time, the deadline is UNKNOWN: ask the firm; do not supply a time yourself.

## Scheduled checks

Scheduling follows `references/automation-schedule.md`. Offer the task list that fits this profile (no Friday
tasks without a weekend rule, no news task without a news rule) and create tasks only after the user says yes.
Each scheduled run is read-only and reports "SharpTrader not reachable" if the tools are not there. Never tell
the user the account is being watched unless tasks are registered and their last runs are recent.

## Validation before you answer

- Every time shown has its zone; the deadline appears in firm time and SharpTrader time.
- Clock changes within 21 days are mentioned when a fixed SharpTrader time depends on them.
- A position without `open_time`, an empty news list, a rule without a time: each is listed as UNKNOWN.
- Nothing was closed or cancelled.

## Output

Header, then: "Applies now" (windows, restrictions), deadlines table

| Deadline | Firm time | SharpTrader time | Time left | Stage | Positions / orders affected |
|---|---|---|---|---|---|

news windows table, strategy settings relevant to the deadlines, "needs your decision", "could not check".

## When things go wrong

- The trade session is disconnected inside a closure window: CRITICAL; SharpTrader cannot close what it cannot
  reach. Tell the user to use the broker platform.
- A position was open before the last deadline and is still open: CRITICAL, with ticket, symbol and strategy.
- The user asks you to close positions: allowed only on their explicit instruction for those positions; follow
  `references/safety-and-execution-rules.md`.

## Example

"Weekend close (firm rule: positions closed by Friday 21:45 Europe/Prague) = 20:45 UTC = 20:45 on
SharpTrader's clock, 55 minutes from now: WARNING. Affected: ticket 77 XAUUSD (strategy s-a, no automatic
Friday close configured). Pending orders must also be cancelled. News: calendar is empty, so restricted
windows cannot be checked. Nothing was changed."

## References

`references/weekend-restrictions.md` · `references/news-restrictions.md` · `references/timezone-handling.md` ·
`references/mcp-tool-mapping.md` · `references/automation-schedule.md` ·
`references/compliance-report-templates.md` · `references/safety-and-execution-rules.md`
