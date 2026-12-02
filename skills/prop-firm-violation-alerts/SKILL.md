---
name: prop-firm-violation-alerts
description: >
  Detects potential and actual rule violations on a prop firm challenge or funded account and raises alerts in
  five categories (INFO, WARNING, HIGH RISK, CRITICAL, UNKNOWN): drawdown near a limit, trailing buffer nearly
  used, restricted news approaching, a position near a mandatory closure, weekend holding risk, excessive
  size, a missing or ineffective stop, a prohibited instrument or strategy, an unexpected settings change, a
  broker disconnect during a closure window, and any missing data. Use it for "any alerts", "is anything
  wrong", "am I about to break a rule", "check the account", for a periodic sweep, and after any other
  prop-firm skill finds a problem. Missing data always becomes an UNKNOWN alert; nothing is ignored silently.
metadata:
  version: "1.0.0"
  system: SharpTrader Prop Firm Challenge Manager
---

# Prop Firm Alerts & Violation Prevention

One sweep, one ordered list: what is wrong or about to be, how close, how long until it matters, and what
the user can do. An alert that cannot be evaluated is still an alert: a gap in the data is where breaches hide.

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

The rules profile (the sweep still runs without one and says so), the account's session(s), the previous
settings snapshot and the rolling state if they exist.

## SharpTrader tools (read-only)

`get_overview`, `list_sessions`, `list_strategies`, `get_orders` (`state=open`, `state=rejected`), `get_news`,
`get_strategy_settings` / `get_strategy_instruments` (for change detection), and for the cause of a finding
`get_strategy_log`, `get_session_log`, `get_journal`.

## Workflow

1. `get_overview`, `list_sessions`, `list_strategies`, `get_orders state=open`, `get_news`.
2. Build `facts.json` for the operational alerts:
   - `strategies[]`: `label`, `type`, `status`, `open_orders`, `errors`;
   - `sessions[]`: `name`, `quote_status`, `trade_status`, `open_orders`, `last_tick`, `connection_type`,
     `is_trading_account` (true for the account's sessions), `equity_reported` (false when balance and equity
     are 0.0 or absent on a connected session);
   - `news {event_count}`; `rejected_orders` and the broker's reason; `settings_changes[]` (compare with the
     last snapshot: strategy, parameter, old, new); `in_mandatory_closure_window`;
   - `scheduler_operational` and a note, when you know whether scheduled checks are registered and recent;
   - `data_gaps[]` for anything you tried to read and could not.
3. With a profile, run the calculations: `risk`, `deadlines`, `news-check`, and `matrix` if settings were
   read (same inputs as the other skills).
4. Run `python3 scripts/propfirm_engine.py alerts --profile P.json --risk R.json --deadlines D.json --news N.json --matrix M.json --facts F.json --validation V.json --now <localTime> --pretty`.
5. `state-update --alerts A.json` keeps the ledger: first seen, last seen, resolved. Report new, continuing and
   resolved alerts.
6. For each HIGH RISK or CRITICAL alert, read the relevant log once to state the cause (for example "Strategy
   stopped" eight seconds after the order opened).

## Categories

| Category | Meaning | Examples |
|---|---|---|
| CRITICAL | a limit is reached or a rule is being broken now | loss floor reached; 95% of an allowance used; position held through a closure deadline; trade session down inside a closure window; prohibited strategy running |
| HIGH RISK | a breach is close or possible without further action | 85% used; open stops could reach a limit; position with no effective stop; 15 minutes to a closure with positions open; news window open |
| WARNING | attention needed, time remains | 50% and 70% used; 60 minutes to a closure; news window within 30 minutes; empty news calendar; strategy errors; rejected orders; unexpected settings change; rule review due |
| INFO | noted, no action | clock change ahead; a feed session down with no positions |
| UNKNOWN | cannot be evaluated | no profile; unverified rules; equity not reported; missing peak for a trailing limit; deadline without a time; no scheduled monitoring |

Percent levels and minutes are internal monitoring thresholds, not prop firm rules; say so when you show them.

## Every alert carries

Account, prop firm, challenge type, applicable rule, current measured value, maximum allowed value, remaining
buffer, time until the relevant deadline, recommended corrective action. A field that does not apply is
written "n/a"; a field that could not be read is "UNKNOWN".

Recommended actions are things the user can do. Nothing is executed: closing, stopping, reconnecting or
changing a setting needs their explicit instruction (`references/safety-and-execution-rules.md`).

## Validation before you answer

- Alerts are ordered CRITICAL, HIGH RISK, WARNING, UNKNOWN, INFO.
- Every failed or empty read appears as an UNKNOWN alert with the tool named.
- "No alerts" is said only when the sweep ran completely on verified rules; otherwise say what the sweep did
  not cover.
- The time of the sweep is stated, and that alerts exist only when a sweep runs.

## Output

Header, counts per category, then each alert in the template of
`references/compliance-report-templates.md`, then "resolved since the last sweep" and "not covered".

## When things go wrong

- SharpTrader unreachable: a single CRITICAL-context line if positions were open at the last sweep
  ("cannot see the account since <time>"), otherwise UNKNOWN.
- The engine errors: report the error; do not present an empty list as "all clear".

## Example

```
[HIGH RISK] Stopped strategy still holds 1 open position
Account / firm / challenge: PropAcct / Example Capital / two-step 100k, evaluation 1
Rule: operational (no firm rule): a stopped strategy does not manage its positions
Measured: trend_a is Stopped, ticket 308008257 XAUUSD SELL open, hidden stop 3666.32 not enforced
Allowed: n/a   Buffer left: UNKNOWN (loss not bounded)   Time to deadline: n/a
Recommended action: restart the strategy or close the position; your decision, nothing is done automatically
Source: list_strategies, get_orders, get_strategy_log, 2026-12-02 20:30 UTC
```

## References

`references/risk-calculation-methods.md` · `references/weekend-restrictions.md` ·
`references/news-restrictions.md` · `references/timezone-handling.md` · `references/mcp-tool-mapping.md` ·
`references/compliance-report-templates.md` · `references/automation-schedule.md` ·
`references/safety-and-execution-rules.md`
