# Report, matrix and alert templates

Every output starts with the same header so a reader can judge it:

```
Account: <session name> (****1234)   Prop firm: <name>   Challenge: <type> / <phase>
Rules profile: <profile_id> v<version>, verified <date>, <n> rule(s) unverified
Data read: <get_overview.localTime> (SharpTrader clock)   Firm day: <day_id>, resets in <h:mm>
Equity source: broker-reported | firm dashboard | rebuilt from orders
Mode: READ-ONLY - nothing was changed
```

Rules for all outputs:
- Use the firm's trading day and reset time, never SharpTrader's or UTC's "today".
- Separate **live data** (read in this run) from **stored snapshots** (give their time).
- A missing value is written `UNKNOWN (why)`, never left blank and never guessed.
- Rule compliance and strategy performance are separate sections.
- End with "Needs your decision" (anything that requires an action) and "Could not check" (every data gap).
- Do not predict completion and do not suggest raising risk to reach the target.

## Settings compliance matrix

| Rule | Prop Firm Requirement | SharpTrader Setting | Status | Required Action |
|---|---|---|---|---|

Status: `COMPLIANT`, `WARNING`, `VIOLATION`, `UNKNOWN`, `NOT APPLICABLE`. One row per rule and strategy.
Order rows VIOLATION, UNKNOWN, WARNING, then the rest. Under the table: limitations (rules no setting can
enforce) and the external control proposed for each. Overall status is COMPLIANT only when no row is
VIOLATION, UNKNOWN or WARNING.

## Alert

```
[CRITICAL | HIGH RISK | WARNING | INFO | UNKNOWN] <title>
Account / firm / challenge: ...
Rule: <rule key and short text>
Measured: <value>   Allowed: <limit>   Buffer left: <amount>   Time to deadline: <h:mm or n/a>
Recommended action: <what the user can do; nothing is done automatically>
Source: <tools read>, <time>
```

## Trade preflight

Verdict line (`APPROVED FOR CONSIDERATION`, `WARNING — MANUAL REVIEW REQUIRED`, `BLOCKED — RULE VIOLATION`,
`UNKNOWN — INSUFFICIENT DATA`), then the 15 checks as a table (check, result, detail), then the sentence:
"APPROVED FOR CONSIDERATION means the trade passed compliance checks; it is not permission to execute."

## Daily pre-market report

1. Account status and connection (sessions, strategies running or stopped, errors)
2. Compliance now (matrix overall, rule changes since yesterday)
3. Remaining risk allowance (daily, overall, binding limit, open risk)
4. Overnight positions (ticket, symbol, strategy, floating PnL, stop kind and whether it is effective)
5. News today (restricted windows in firm time and SharpTrader time; calendar loaded or not)
6. Trading restrictions today (session windows, closures, clock changes)

## Daily pre-close report

1. Open exposure (by strategy and symbol, loss if all stops execute)
2. Mandatory closures (deadline, time left, positions and orders affected)
3. Pending orders
4. Daily drawdown now
5. Trading time remaining

## Daily end-of-day report (run after the firm's reset)

1. Balance and equity at the reset (this is also the next day's day-start snapshot)
2. Daily PnL (firm day), trades, by strategy
3. Drawdown (daily peak usage, overall, trailing floor)
4. Compliance events (alerts raised and resolved, deadlines met or missed)
5. Trading performance (win rate, average win and loss, profit factor)
6. Challenge progress (target, trading days, consistency)
7. Open positions carried over
8. Next-day risk considerations (news, closures, remaining allowance)

## Friday report

1. Weekend holding compliance (rule, deadline, result: all closed / still open)
2. Open positions and pending orders at the deadline
3. News and holidays for the days until trading resumes (state what the calendar does not cover)
4. Weekly performance (firm days of this week)

## Weekly compliance report

Alerts by category, rule changes, settings changes, unverified rules still open, checks that did not run.

## Monthly report

1. Monthly PnL (by firm day and week)
2. Maximum drawdown (closed balance; intraday equity only if snapshots exist)
3. Consistency metrics
4. Rule violations and warnings (dated)
5. Trading statistics, by strategy
6. Change in challenge progress since the previous month
