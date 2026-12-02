# Validation and test results

Run on 2026-12-02 (engine 1.0.0). Reproduce with `python3 tools/validate_plugin.py`.

## Engine tests: 110 passed, 0 failed

`python3 tests/test_engine.py` (standard library only; synthetic rule sets of an invented firm).

| Area (spec phase 7) | Test group | Tests | What is covered |
|---|---|---|---|
| Daily reset calculations | TimeTests | 8 | firm day window, 23 h and 25 h days at clock changes, fixed offsets, previous and next weekly and daily deadlines |
| Rules profile | ValidateTests | 9 | sources and dates required, unverified rules, stale rules, contradictory settings |
| Balance rebuild | DeriveStateTests | 3 | balance, day-start values and peaks rebuilt from order history, gaps reported |
| Static drawdown | StaticDrawdownTests | 9 | daily and overall floors, the four internal thresholds, breach, buffer, missing equity gives UNKNOWN |
| Trailing drawdown | TrailingDrawdownTests | 9 | intraday equity peak, end-of-day balance and equity, lock at the starting balance, higher-of daily reference, lower-bound peaks, firm dashboard override |
| Open risk | OpenRiskTests | 4 | loss at stops, hidden stops of stopped strategies counted as no stop, by strategy and symbol |
| Weekend restrictions | DeadlineTests | 11 | Friday deadline in firm time and SharpTrader time, 60 and 15 minute stages, positions held through a deadline, summer and winter time |
| News restrictions | NewsTests | 7 | window before and after, currency matching, approaching and open windows, empty calendar gives UNKNOWN |
| Trade preflight | PreflightTests | 14 | the 15 checks and the four verdicts |
| Progress | ProgressTests | 6 | target, trading days by firm day, consistency, statistics |
| Settings matrix | MatrixTests | 10 | news filter, Friday close time, sizes, stops, prohibited strategy types |
| Alerts | AlertTests | 5 | categories, required fields, missing data never dropped |
| Versions and state | DiffAndStateTests | 4 | rule changes between profile versions, rolling state |
| List rules | ListRuleTests | 10 | an empty list is "not analysed" and never "no rule"; mandatory close times on every weekday; verdict wording |
| Command line | CliTests | 1 | every command, error exit code |

## Structure: 59 checks passed

`tools/validate_plugin.py`: manifest, eight skills with matching names, description limits, required sections,
every referenced file present, shared files identical in all skills, JSON Schema accepts the template and the
example, engine has no network or process access. `claude plugin validate .` also accepts the plugin (it notes
that no license file and no icon are included, which matters only for a public directory listing).

## Control Center page: 40 renders passed

`tools/check_control_center.py`: ten tabs at two widths, with the real snapshot (no challenge linked) and with
`tests/fixtures/control-center.synthetic.json` (a linked synthetic challenge). No script errors, no
unformatted values, no sideways scrolling.

## Live read-only run against SharpTrader 1.0.0 (2026-12-02 21:13 UTC)

Only read tools were called. With no rules profile the engine returned: settings matrix 42 rows (28 UNKNOWN,
12 WARNING, 2 NOT APPLICABLE), overall UNKNOWN; risk HIGH RISK because one open position had no effective
stop; 18 alerts (3 HIGH RISK, 7 WARNING, 7 UNKNOWN, 1 INFO).

## Not tested

- The skills run by a fresh Claude session on test prompts (trigger and behaviour evaluation).
- A real firm's rules: no firm has been named, so the Rules Analyzer has not been run end to end.
- Scheduled execution: creating a scheduled task was not permitted in the build session, so whether a
  scheduled run can reach SharpTrader is unverified.
- Any write action in SharpTrader: none was called.
