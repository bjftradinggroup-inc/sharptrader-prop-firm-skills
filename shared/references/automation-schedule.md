# Monitoring schedule and automation

## What a chat scheduler can and cannot do

A Claude scheduled task starts a **fresh session** at each run. It can read SharpTrader only if the run has the
SharpTrader MCP tools: for a server installed on the user's computer that means the computer is on, the Claude
desktop app is open and online, and the task was set to require that computer. Check instead of assuming:
the first step of every run is to load `get_overview` and call it; if that fails, the run reports
"SharpTrader not reachable" and stops.

Known limits (verify against the scheduling tool's own description when you create tasks):
- shortest repeat is normally **one hour**; a run can start late or be delayed;
- a run that needs an approval nobody is there to give stops;
- nothing runs while the computer or the app is off.

So: **never describe this as continuous monitoring.** Say which tasks are registered, when each last ran, and
what happens between runs (nothing).

## Proposed schedule and how it maps

Times are on the **firm's clock**: create tasks with the firm's timezone so they follow its clock changes.

| Monitoring task | Proposed | With scheduled tasks | Skill |
|---|---|---|---|
| Account compliance check | every 15 min | hourly at best | violation-alerts |
| Drawdown monitoring | every 1 min | **not possible**: needs an independent monitor | risk-guardian |
| Pre-market validation | before each session | daily, fixed time before the session | compliance-reporter |
| News restriction review | every morning and before events | daily; "before each event" only at the hourly check | session-guardian |
| Pre-close position review | 60 and 15 min before closure | two tasks at fixed times (deadline -60, -15) | session-guardian |
| Daily performance report | after the reset | daily, a few minutes after the reset; also stores the day-start snapshot | compliance-reporter |
| Friday weekend check | before the deadline | Friday, deadline -60 and -15, and one after it to verify | session-guardian |
| Weekly compliance report | after the last session | weekly | compliance-reporter |
| Monthly performance report | end of month | monthly | compliance-reporter |
| Official rule verification | weekly and on changes | weekly | rules-analyzer |

Adjust to the account: no weekend rule means no Friday tasks; no news rule means no news task. Do not create a
task for a rule the profile does not have.

## Before creating any scheduled task

1. A validated profile exists and is linked to a session (`sharptrader_sessions`).
2. The user has said yes to the list of tasks (name, time, what it reads). Creating tasks is the user's decision.
3. List the existing scheduled tasks first; do not duplicate.
4. Ask where alerts should go. A report nobody sees is not a control.

## Task prompt template

Each task prompt must stand alone:

```
Read-only check for prop firm account <profile_id> (SharpTrader). Nobody is watching: ask no questions.
1. Load the SharpTrader tools get_overview, list_sessions, list_strategies, get_orders, get_order_history,
   get_news and call get_overview. If it fails, record "SharpTrader not reachable at <time>" and stop.
2. Load the rules profile from <where it is stored>. If it is missing or invalid, record that and stop.
3. Run the <skill name> skill for this account: <the specific check>.
4. Never call a tool that connects, disconnects, starts, stops, closes, sends, cancels, refreshes or updates.
5. Record the run (time, status, summary, alerts, data gaps) in <rolling state / Control Center data>.
6. Report to <alert channel> only if: an alert is WARNING or higher, a deadline stage is reached,
   data was missing, or the previous run is overdue.
```

## What needs an independent monitor

One-minute drawdown monitoring, 15-minute compliance checks and guaranteed pre-close timing cannot rest on a
chat scheduler. They need a component that runs beside SharpTrader all the time. Two designs, **neither
installed or assumed**; both need the owner's authorization, and nothing goes on the VPS without it:

- **Native guard in SharpTrader**: evaluates equity against the profile's floors on every price update with the
  firm's method, raises alerts, and (only if separately authorized) pauses new entries. Exposed read-only as
  `get_guard_status`. This is the only design that sees intraday equity peaks.
- **External watcher**: a small always-on process that calls the SharpTrader MCP endpoint with a read-only token
  every minute, runs `propfirm_engine.py`, and sends alerts. It needs `get_account_info` (see
  `mcp-tool-mapping.md` section 5) to be exact on sessions that report no equity.

Until one exists, drawdown is checked only when a run happens, and SharpTrader's own per-strategy equity
manager is the only thing acting between runs.

## Run log and heartbeat

Every run appends `{task, at, status, summary}` to the rolling state (`state-update --run`). A dashboard or the
next run can then show "last run 3 h ago, expected hourly" instead of silently trusting the schedule.
