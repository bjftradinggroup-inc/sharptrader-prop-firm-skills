# Automation

The full design is in `shared/references/automation-schedule.md` (also inside every skill). In short:

| Wanted | Possible with Claude scheduled tasks | Otherwise |
|---|---|---|
| Drawdown every minute | no | independent monitor beside SharpTrader |
| Compliance check every 15 minutes | hourly at best | independent monitor |
| Pre-market, pre-close (60 and 15 minutes), after-reset, Friday, weekly, monthly, weekly rule check | yes, at fixed times on the firm's clock | - |

Conditions for any scheduled run: the computer that has the SharpTrader MCP connection is on, the Claude
desktop app is open, the task is allowed to use that computer, and nobody needs to approve anything during the
run. Each run starts by calling `get_overview`; if that fails it reports "SharpTrader not reachable" and stops.

Scheduled tasks are created only after a rules profile exists (their times come from the firm's reset time and
deadlines) and only after you approve the list. Every run is read-only and appends to the run log, so the
Control Center can show when the last check really happened.

The independent monitor (a native guard in SharpTrader, or a small watcher using a read-only token) is a
proposal. Nothing has been installed on the VPS and nothing will be without your authorization.
