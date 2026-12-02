---
name: prop-firm-trade-preflight
description: >
  Runs fifteen compliance checks on ONE proposed order for a prop firm challenge or funded account before it
  is placed: instrument, account status, size, leverage, stop-loss, maximum loss, daily and overall drawdown,
  exposure, news, holding time, strategy prohibitions, session health, spread and correlated positions. Use it
  whenever the user describes a trade they are considering (symbol, side, size, stop), asks "can I take this
  trade", "is this size ok", "would this break the daily limit", or asks for an order to be placed: the
  preflight comes first. It returns a verdict and never executes anything.
metadata:
  version: "1.0.0"
  system: SharpTrader Prop Firm Challenge Manager
---

# Trade Preflight Compliance

One proposed order in, one verdict out, with the reason for each of fifteen checks. The verdict is about the
firm's rules and the account's loss allowance. It is not a view on whether the trade is a good idea, and
`APPROVED FOR CONSIDERATION` is not permission to execute.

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

From the user (ask once for what is missing): symbol, side, size, order type, entry price, stop-loss price
and where the stop will sit (at the broker or hidden in SharpTrader), take-profit, expected holding time,
planned time if not now, and what kind of trade it is (discretionary, or the strategy that produces it).
From the profile and SharpTrader: everything else.

## SharpTrader tools (read-only)

`get_overview`, `list_sessions`, `get_orders` (`state=open`), `get_order_history`, `get_news`,
`get_strategy_instruments` (`live=true`: current bid, ask and spread, only for symbols a strategy trades).

## Workflow

1. Build the account state exactly as `prop-firm-risk-guardian` does (`references/risk-calculation-methods.md`).
2. Build `trade.json` (shape: `references/examples/trade.synthetic.json`):
   - `volume_lots`: convert FIX units to lots only when the contract size is known;
   - `value_per_price_unit`: money per 1.0 of price move for this size, in account currency. On a FIX
     session with the quote currency equal to the account currency it is the number of units. If you cannot
     establish it, leave it `null`: the loss is then unbounded for the checks;
   - `notional_account_currency`: units x price, converted if needed;
   - `stop_kind`: `broker`, `hidden` or `none`;
   - `strategy_categories`: from `references/strategy-classification.md`, `["discretionary"]` for a manual idea;
   - `expected_hold_seconds`, `planned_open_time`, `asset_class`, `session`.
3. Build `context.json` (shape: `references/examples/context.synthetic.json`): the session's connection
   status and last tick, the news events and SharpTrader's news window, the current spread and the largest
   spread the user accepts, notional of open positions, positions that move with this trade (same instrument,
   shared currency), SharpTrader's UTC offset.
4. Run `python3 scripts/propfirm_engine.py preflight --profile P.json --state S.json --trade T.json --context C.json --now <localTime> --pretty`.
5. Present the verdict and the table. Stop there.

## The fifteen checks

| # | Question | Blocks when |
|---|---|---|
| 1 | Is the instrument permitted? | prohibited or not on the allowed list |
| 2 | Is the account allowed to trade now? | breached or disabled account, outside permitted hours, deadline passed |
| 3 | Is the order size permitted? | above the firm's lots per order |
| 4 | Is leverage sufficient? | margin needed above free margin, or notional above the firm's leverage |
| 5 | Is the stop-loss appropriate? | firm requires a stop and there is none, or requires it at the broker and it is hidden |
| 6 | What is the maximum expected loss? | above the firm's risk per trade |
| 7 | Could it violate the daily drawdown limit? | this trade alone, or with all open stops and the internal buffer, reaches the floor |
| 8 | Could it violate the overall drawdown limit? | same, against the overall floor |
| 9 | Would it exceed maximum exposure? | open positions or total lots above the firm's limit |
| 10 | Does it conflict with news restrictions? | opening inside a restricted window |
| 11 | Does it conflict with holding-time restrictions? | expected to be open past a closure deadline, or shorter than a minimum holding time |
| 12 | Does it conflict with strategy prohibitions? | its category is prohibited |
| 13 | Are quote and trade sessions healthy? | never blocks: an unhealthy session makes the result UNKNOWN |
| 14 | Is the current spread acceptable? | never blocks: warning |
| 15 | Are correlated positions increasing total risk? | never blocks: warning with the combined loss |

## Verdict

- `BLOCKED — RULE VIOLATION`: at least one check blocks.
- `UNKNOWN — INSUFFICIENT DATA`: no block, but a required check could not be evaluated (missing equity,
  empty news calendar while a news rule exists, no stop, unhealthy session ...).
- `WARNING — MANUAL REVIEW REQUIRED`: no block and nothing required is unknown, but a check warns (an
  unverified rule, rebuilt equity, a hidden stop, a news window approaching, correlated positions).
- `APPROVED FOR CONSIDERATION`: every check passed on verified rules and reported data.

Always add: "APPROVED FOR CONSIDERATION means the trade passed compliance checks; it is not permission to
execute."

## Execution

This skill never sends, changes or cancels an order. Placing the trade is the user's own action in their
platform. If the user tells you to place it, do not use SharpTrader's non-toxic order tools for it: they are
outside this system (`references/mcp-tool-mapping.md` section 6). Do not resize a blocked trade until it
"fits" unless the user asks what size would pass; then compute it, and run the preflight again on that size.

## Validation before you answer

All fifteen checks are present; each UNKNOWN names the missing input and where it could come from; the data
time and equity source are stated; no check was passed on an assumed rule.

## Output

Verdict line, the trade restated in one line, then

| # | Check | Result | Detail |
|---|---|---|---|

then daily and overall room left after the worst case, and "needs your decision" / "could not check".

## When things go wrong

- No rules profile: every rule check is UNKNOWN; say so and offer `prop-firm-rules-analyzer` first.
- The session does not report equity and there is no starting balance: checks 7 and 8 are UNKNOWN.
- The news list is empty while the firm restricts news: check 10 is UNKNOWN, never a pass.
- The engine exits with an error: report it; an error is not an approval.

## Example

"BLOCKED — RULE VIOLATION. BUY 0.5 lot XAUUSD, stop 100.0 away: loss at the stop 5,000 against a daily
allowance of 4,950 remaining (check 7). Checks 1-6 and 8-15 pass. A stop 10.0 away (loss 500) would leave 4,200
after the internal buffer. No order was sent."

## References

`references/risk-calculation-methods.md` · `references/news-restrictions.md` ·
`references/weekend-restrictions.md` · `references/timezone-handling.md` ·
`references/strategy-classification.md` · `references/mcp-tool-mapping.md` ·
`references/safety-and-execution-rules.md` · `references/examples/trade.synthetic.json` ·
`references/examples/context.synthetic.json`
