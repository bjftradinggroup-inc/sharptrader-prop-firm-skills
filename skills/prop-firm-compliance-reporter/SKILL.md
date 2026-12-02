---
name: prop-firm-compliance-reporter
description: >
  Produces structured compliance and performance reports for a prop firm challenge or funded account: daily
  pre-market, daily pre-close, daily end-of-day, Friday, weekly and monthly, each in the firm's own trading day
  and reset period. Use it whenever the user asks for a report, a summary of the day or week, a pre-market or
  pre-close check, a Friday report, a monthly report, wants reports scheduled, or wants the Prop Firm Challenge
  Control Center refreshed. It gathers the other prop-firm skills' results into one document and marks every
  gap; it changes nothing in SharpTrader.
metadata:
  version: "1.0.0"
  system: SharpTrader Prop Firm Challenge Manager
---

# Prop Firm Compliance Reporter

Turn one read of the account into a report a person can act on in a minute: what is true now, what needs a
decision, what could not be checked. Each report type answers a different question at a different time of the
firm's day; the building blocks are the same checks the other skills run.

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

The rules profile, the account's session(s), the report type, and the rolling state if one exists.

## SharpTrader tools (read-only)

All read tools listed in `references/mcp-tool-mapping.md` section 1, as each section needs them.

## Report types

| Report | Run it | Sections (`references/compliance-report-templates.md`) |
|---|---|---|
| Daily pre-market | before the session the user trades | account status, compliance now, remaining risk allowance, overnight positions, upcoming news, trading restrictions today |
| Daily pre-close | before the firm's closure or reset | open exposure, mandatory closures, pending orders, daily drawdown, trading time remaining |
| Daily end-of-day | just after the firm's reset | balance and equity, daily PnL, drawdown, compliance events, trading performance, challenge progress, open positions, next-day risk |
| Friday | before and after the weekend deadline | weekend holding compliance, open positions, pending orders, news and holidays, weekly performance |
| Weekly compliance | after the last session of the week | alerts by category, rule and settings changes, unverified rules, checks that did not run |
| Monthly | first firm day of the next month | monthly PnL, maximum drawdown, consistency, violations and warnings, statistics, change in progress |

"Day", "week" and "month" are the firm's: boundaries come from `daily_reset_time` and `daily_reset_timezone`.

## Workflow

1. `get_overview` for the time; `validate-profile`.
2. Collect once, reuse everywhere: sessions, strategies, open orders, order history for the period, news.
3. Run the engine commands the report needs: `risk`, `deadlines`, `news-check`, `progress`, `matrix` (when
   settings were read), then `alerts` over those results.
4. Fill the template for the report type. Each figure carries its source: live read with its time, or a
   stored snapshot with its time.
5. `state-update` with the snapshot, the alerts and a run entry (`{task, status, summary}`), if storage exists.
   The end-of-day report run just after the reset is what stores the next day's day-start balance and equity.
6. Deliver the report where the user wants it (reply, document, the Control Center's data).

## Output

The report in the template of its type, starting with the standard header and ending with "Needs your
decision" and "Could not check". Say where it was saved and, for a scheduled run, when the next one is due.

## Recurring reports

Create recurring tasks only where a scheduler exists and only after the user approves the list
(`references/automation-schedule.md`): the times derive from this profile's reset time and deadlines, on the
firm's clock. Each run is a fresh session, must find the SharpTrader tools and the stored profile itself, and
must say so when it cannot. Where no scheduler is available, say that the reports are produced on request.

## The Control Center

The "SharpTrader — Prop Firm Challenge Control Center" is a ten-tab page that shows the latest saved results.
The page is `assets/control-center/index.html`; it reads one file beside it, `data/control-center.json`
(`references/control-center-data.md`). To set it up, publish the page with a first data file; to refresh it,
publish a new data file next to the unchanged page. Write only what was read or computed in this run, with its
time; keep earlier incidents and run entries; never fill a panel with invented or example figures. The page
labels everything as a snapshot and shows its age.

## Validation before you answer

- The header states account, firm, phase, profile version and verification date, data time, equity source.
- Compliance and performance are separate sections.
- Every section either has data with its time or says `UNKNOWN (why)`.
- No completion forecast, no advice to raise risk.
- "Needs your decision" and "Could not check" close the report.

## When things go wrong

- SharpTrader cannot be reached: the report is one line saying so, with the time; do not reuse old figures as
  current.
- No profile: produce the account-status sections that need no rules, mark all rule sections UNKNOWN, and point
  to `prop-firm-rules-analyzer`.
- A scheduled run finds the previous run overdue: report that first.

## Example (end-of-day, shortened)

```
Account: PropAcct (****0001)  Firm: Example Capital  Challenge: two-step 100k / evaluation 1
Rules: example-capital-2step-100k-p1 v1, verified 2026-12-01, 6 rules unverified
Data read: 2026-12-02 23:05 UTC  Firm day 2026-12-02 closed (reset 00:00 Europe/Prague)
Equity source: rebuilt from orders   Mode: READ-ONLY

Balance 100,250  Equity 100,150  (day-start values stored for 2026-12-03)
Daily PnL +50 (2 trades)   Daily loss allowance used at the peak: UNKNOWN (no intraday snapshots)
Overall: floor 90,000, remaining 10,150
Compliance events: none raised, none resolved
Progress: 250 of 10,000 (2.5%), trading days 3 of 4
Needs your decision: nothing
Could not check: news (calendar empty), margin (not exposed)
```

## References

`references/compliance-report-templates.md` · `references/automation-schedule.md` ·
`references/risk-calculation-methods.md` · `references/timezone-handling.md` ·
`references/weekend-restrictions.md` · `references/news-restrictions.md` · `references/mcp-tool-mapping.md` ·
`references/control-center-data.md` · `references/safety-and-execution-rules.md` ·
`assets/control-center/index.html`
