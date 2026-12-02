---
name: prop-firm-settings-validator
description: >
  Compares the actual SharpTrader configuration (sessions, strategies, lot sizes, stops, schedules, news
  filter, equity guards, strategy type) with the verified rules of a prop firm challenge and produces a
  compliance matrix with the exact changes needed. Use it whenever the user asks whether their SharpTrader
  setup, a strategy or a setting is allowed, safe or compliant on a prop firm account; before a strategy is
  started on a challenge or funded account; after any settings change or rule change; and for requests such as
  "check my settings", "is this strategy allowed", "will this break the rules", "validate my SharpTrader
  against the challenge". It reads settings and never changes them.
metadata:
  version: "1.0.0"
  system: SharpTrader Prop Firm Challenge Manager
---

# SharpTrader Settings Validator

Answer one question with evidence: does what SharpTrader is configured to do fit what this firm allows? The
result is a matrix, one row per rule and strategy, with a status and the exact action. Many firm rules are
about outcomes (drawdown, weekend exposure); a setting can only back them up. Say so in the row instead of
calling a missing safeguard "compliant".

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

The rules profile of the account, and the SharpTrader session name(s) that trade it
(`sharptrader_sessions`). Without a valid profile stop and hand over to `prop-firm-rules-analyzer`.

## SharpTrader tools (read-only)

`get_overview`, `list_sessions`, `list_strategies`, `get_strategy_settings`, `get_strategy_instruments`,
`get_news`, `get_flow_profile`, and `list_non_toxic_orders` only for two facts (how a session counts volume,
which sessions can hold a stop at the broker). Field notes: `references/mcp-tool-mapping.md`.

## Workflow

1. `validate-profile` on the profile; list its unverified rules up front.
2. `get_overview`: take `localTime` and its offset (SharpTrader's clock) and the session and strategy list.
3. Select the strategies whose sessions include the account's session. Strategies on other accounts are not
   judged here; a two-leg strategy with one leg on this account is.
4. For each selected strategy read `get_strategy_settings` and `get_strategy_instruments`.
5. Build `facts.json` (shape: `references/examples/settings-facts.synthetic.json`):

   | facts field | from |
   |---|---|
   | `sharptrader.local_utc_offset` | offset of `get_overview.localTime` |
   | `news.before_seconds`, `after_seconds`, `event_count`, `enabled_count`, `include_high` | `get_news` options (convert units to seconds), `eventCount`, `enabledCount` |
   | `flow.hold_median_seconds`, `hold_p10_seconds`, `held_under_60s_percent`, `trades`, `period` | `get_flow_profile` for the session, `asTheBrokerSeesIt` |
   | strategy `label`, `type`, `status`, `open_orders` | `list_strategies` |
   | `trade_sessions` | `SlowSessionName`, `SlowSessionName1/2` (not the feed in `FastSessionName`) |
   | `two_leg`, `single_session` | two slow sessions present; `singleSession` |
   | `use_news_filter`, `news_action` | `UseNewsFilter`, `NewsAction` |
   | `time_to_start`, `time_to_stop`, `trading_intervals` | `TimeToStartTrade`, `TimeToStopTrade`, instrument `TradingIntervals` |
   | `close_on_days`, `close_time` | `CloseOnMonday` ... `CloseOnSaturday`, `CloseTime`; `null` when the type has no such settings |
   | `equity_manager` | `equityManagerEnabled`, `equityManagerUnits`, `maxLoss`, `maxProfit` |
   | `equity_control` | `EnableEquityControl`, `MaxEquityLossPercent`, `MaxEquityLossValue`, `EquityLowBarrrier` |
   | `min_order_lifetime_seconds` | `MinOrdLifetime` (omit when the type has none) |
   | `categories`, `category_evidence`, `flags` | `references/strategy-classification.md` |
   | instrument `symbol`, `enabled`, `volume` | `Name`, `Enabled`, the largest of `Lots` / `Lots1` / `Lots2` |
   | `volume_units`, `volume_lots` | units on FIX sessions; convert to lots only when the contract size is known, else `null` |
   | `stop_loss_points`, `stop_kind` | `StopLoss`; `hidden` unless a broker-side stop is proven |
   | `worst_case_loss_per_trade` | `StopLoss x 10^-Digits x units` when quote currency = account currency, else `null` |

6. Run `python3 scripts/propfirm_engine.py matrix --profile P.json --facts facts.json --now <localTime> --pretty`.
7. Read every row. Add what only you can see (for example a custom bot the user described). Never soften a
   VIOLATION.
8. For each row that needs a change, write the exact change: setting, current value, proposed value, the tool
   that would make it, whether the strategy must be stopped, and "needs your approval". Do not apply it.

## What the statuses mean

| Status | Meaning |
|---|---|
| COMPLIANT | the rule is VERIFIED and the setting satisfies it |
| WARNING | a safeguard is missing or partial, the rule is unverified but the setting would pass, or a clock change will soon move a deadline |
| VIOLATION | the setting permits or does something the rule prohibits (wrong value, prohibited strategy category, prohibited instrument) |
| UNKNOWN | the rule or the setting could not be established |
| NOT APPLICABLE | the firm has no such rule, or no setting can represent it |

Overall is COMPLIANT only when no row is VIOLATION, UNKNOWN or WARNING. Never report a fully compliant account
on assumptions.

Points that are easy to get wrong:
- `NewsAction = 0` trades only inside the news window; with a news restriction that is a VIOLATION.
- The news filter blocks new entries only; exits inside the window are not prevented by any setting.
- Time settings are on SharpTrader's clock. The engine converts the firm's deadline and warns when a clock
  change within 21 days will move it (`references/timezone-handling.md`).
- Strategy stops are hidden: they protect only while SharpTrader is connected and the strategy is running.
- A prohibited strategy category is a VIOLATION that no setting fixes. Options that alter how order flow
  looks are reported as facts and never offered as a remedy.

## When no parameter exists

Say so in the row's limitation and propose the external control: which skill watches it, how often, and what
that does not cover. Examples: weekend closure for a strategy type without `CloseOn<Day>` (Session Guardian
warnings 60 and 15 minutes before), the firm's daily loss method (Risk Guardian), leverage and margin (not
exposed by MCP: platform figures).

## Validation before you answer

- Every row names the strategy it is about and quotes the real setting names and values.
- No row is COMPLIANT on an unverified rule, an unconverted unit or an unread setting.
- Deadlines were compared on SharpTrader's clock, with the clock-change warning where it applies.
- Nothing was changed in SharpTrader.

## Output

Header and matrix as in `references/compliance-report-templates.md`:

| Rule | Prop Firm Requirement | SharpTrader Setting | Status | Required Action |
|---|---|---|---|---|

Then: counts per status, limitations with their external control, the recommended changes awaiting approval,
and every data gap.

## When things go wrong

- A settings call fails: retry once, then the affected rows are UNKNOWN.
- The profile is missing a rule: the row is UNKNOWN and the action is "verify with the firm".
- Units cannot be converted to lots: UNKNOWN for position size, with the missing contract size named.

## Example row

| News trading | No open / close from 120 s before to 120 s after high impact events | UseNewsFilter=False, NewsAction=0; window 10 s / 10 s; 0 events loaded | VIOLATION | Set UseNewsFilter=true and NewsAction=1, window at least 120 s each side, load the calendar. Strategy must be stopped; needs your approval |

## References

`references/mcp-tool-mapping.md` · `references/strategy-classification.md` · `references/rules-schema.md` ·
`references/timezone-handling.md` · `references/news-restrictions.md` · `references/weekend-restrictions.md` ·
`references/compliance-report-templates.md` · `references/safety-and-execution-rules.md` ·
`references/examples/settings-facts.synthetic.json`
