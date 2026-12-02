# SharpTrader Prop Firm Challenge Manager

Eight coordinated Claude skills for traders who run a proprietary trading firm challenge or funded account
through SharpTrader. The aim is to finish the challenge without an avoidable rule breach: know the firm's
real rules, check SharpTrader against them, watch the loss limits with the firm's own method, respect session,
weekend and news rules, and screen every trade before it is placed.

Everything is **read-only by default**. The skills read SharpTrader through its MCP server, calculate, warn
and recommend. They do not place orders, close positions or change settings unless you explicitly tell them
to, one action at a time. They never suggest ways to hide activity or get around a firm's rule.

![Control Center, example data](docs/screenshots/prop-firm-control-center-overview.webp)

*Screenshots show an illustrative example account, not a real one.*

## Install

- **Ready-made plugin:** download [`dist/sharptrader-prop-firm-challenge-manager.plugin`](dist/sharptrader-prop-firm-challenge-manager.plugin) and open it in Claude (desktop app), or unzip it into your plugins folder.
- **From this source:** `python3 tools/sync_shared.py` copies the shared references and the engine into each skill folder under `skills/`; each folder is then a self-contained skill.

The repository keeps one copy of the shared files in `shared/`; the plugin in `dist/` already has them inside every skill.

## The skills

| Skill | Ask for it like this | Result |
|---|---|---|
| `prop-firm-rules-analyzer` | "Set up my two-step 100k challenge at <firm>, phase 1" | a rules profile: every rule with its official source and date, unverified ones listed with questions for the firm |
| `prop-firm-settings-validator` | "Check my SharpTrader settings against the challenge" | compliance matrix: rule, requirement, setting, status, required action |
| `prop-firm-risk-guardian` | "How much can I still lose today?" | daily and overall allowance by the firm's method, open risk, which strategy carries it |
| `prop-firm-session-guardian` | "Do I have to close before the weekend?" | deadlines in firm time and SharpTrader time, positions affected, news windows |
| `prop-firm-trade-preflight` | "Can I buy 0.5 lot gold with a stop at 3654?" | fifteen checks and a verdict (never an execution) |
| `prop-firm-performance-tracker` | "How far am I from passing?" | target, trading days, consistency, statistics, no forecasts |
| `prop-firm-compliance-reporter` | "Give me the end-of-day report" | pre-market, pre-close, end-of-day, Friday, weekly, monthly reports |
| `prop-firm-violation-alerts` | "Is anything wrong with the account?" | alerts: INFO, WARNING, HIGH RISK, CRITICAL, UNKNOWN |

Order of use: Rules Analyzer first (it creates the profile everything else reads), then Settings Validator,
then the others as needed.

## Requirements

- SharpTrader with its MCP server (AI Agents module) connected to Claude, with the `read` permission. No other
  permission is needed.
- Code execution for the calculation engine (Python 3.9+, standard library). On Windows add `pip install tzdata`.
  Without code execution the skills fall back to the formulas in their references and say so.
- Web access for the Rules Analyzer (the firm's official pages).

## What is inside

```
.claude-plugin/plugin.json
skills/<eight skills>/SKILL.md, references/, scripts/      each skill is self-contained
shared/references/                                          the single source of the shared files
shared/scripts/propfirm_engine.py                           calculation engine (read-only, no network)
shared/ground-rules.md                                      the block repeated in every SKILL.md
control-center/index.html                                   the Control Center page (reads data/control-center.json)
tests/                                                      100 tests on synthetic rule sets
tools/sync_shared.py, tools/validate_plugin.py              maintenance
docs/                                                       adding a firm, automation, test results
```

Shared references: rules schema (+ JSON Schema, template, synthetic example), risk calculation methods,
timezone handling, weekend restrictions, news restrictions, MCP tool mapping and capability matrix, report
templates, strategy classification, safety and execution rules, automation schedule, Control Center data.

## Where your data lives

A rules profile is a JSON file, one per firm, challenge, phase and account. Claude saves it where you say: a
folder you connect, your Claude Project's documents, or a file handed back to you. Rolling state (observed
equity peaks, day-start values, alert history, run log) sits beside it. Account numbers are stored masked.

## Limits you should know

- **Not continuous monitoring.** A check runs when you ask or when a scheduled task fires (hourly at best, and
  only while your computer and the Claude desktop app are on). One-minute drawdown monitoring needs a component
  that runs beside SharpTrader; see `docs/AUTOMATION.md`.
- **FIX sessions report no balance or equity.** Figures are rebuilt from the starting balance and the order
  history, or you enter the firm dashboard's numbers. Commissions and swaps are often missing there, so the
  real balance can be lower.
- **Stops in SharpTrader strategies are hidden.** They work only while SharpTrader is connected and the
  strategy is running.
- **The firm decides.** These skills read the firm's published rules; the firm's own dashboard and its
  interpretation are final. An unverified rule is flagged, never assumed.
- Not financial advice. A passed preflight is not a recommendation to trade.

## Maintaining the plugin

Edit only `shared/` and the `SKILL.md` files, then:

```
python3 tools/sync_shared.py          copy shared files into every skill
python3 tools/validate_plugin.py      structure, metadata, consistency, schema, engine, tests
```

See `docs/ADDING-A-PROP-FIRM.md` for adding a firm or account and `docs/TEST-RESULTS.md` for the test run.

## Links

- Page: https://bjftradinggroup.com/mcp-for-trading/
- SharpTrader MCP server: https://github.com/bjftradinggroup-inc/sharptrader-mcp
- Non-toxic skills: https://github.com/bjftradinggroup-inc/sharptrader-non-toxic-skills
- Telegram: @borisfesenko

No license file is included yet.
