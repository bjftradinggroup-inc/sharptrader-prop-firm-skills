# Weekend, overnight and mandatory-close restrictions

Not every firm prohibits weekend holding, and there is no universal Friday closing time. Use only what the
profile of the selected challenge says.

## In the profile

- `weekend_holding_allowed.value`: `allowed` true / false; if false, `close_deadline {weekday, time, timezone}`,
  `applies_to` (all, asset classes or symbols), `exceptions[]` (for example instruments that trade at
  weekends), `pending_orders_must_be_cancelled`, `reopen_after`.
- `overnight_holding_allowed.value`: `allowed`; if false, `close_deadline {time, timezone, weekdays[]}`.
- `mandatory_close_times[]`: any other fixed closure (before a session break, before rollover, ...).
- Different account variants of one firm often differ here: check the variant in the profile.

If the firm prohibits weekend holding but gives no time ("before the market closes"), the deadline is
**unknown**: the market close depends on the broker and instrument, and MCP has no session-times tool. Mark it
`UNVERIFIED` / `AMBIGUOUS` and ask the firm. Do not invent 21:00 or 22:00.

## Computing

`deadlines --profile P.json --now <localTime> --sharptrader-offset <+HH:MM> --state S.json`
(`S.json` carries `open_positions[]` and `pending_orders[]` with `symbol`, `asset_class`, `open_time`).

It returns, per deadline: the instant in UTC, firm time and SharpTrader time, minutes remaining, the stage and
the positions and orders it applies to.

| Stage | Meaning | Alert when positions are affected |
|---|---|---|
| `NOT_DUE` | more than 60 minutes | INFO |
| `WARN_60` | 60 minutes or less | WARNING |
| `WARN_15` | 15 minutes or less | HIGH RISK |
| `PAST_DUE` | a position opened **before** the last deadline is still open | CRITICAL |

60 and 15 minutes are internal warning times. `PAST_DUE` is decided from each position's `open_time`, so a
position opened after the market reopened is not flagged. A position with no `open_time` is reported UNKNOWN.

## Friday procedure (read-only)

1. `get_orders state=open` and `state=pending` for the account's sessions; note the pending-order caveat in
   `mcp-tool-mapping.md`.
2. Run `deadlines`. For each affected position give: ticket, symbol, strategy, time left, and whether its
   strategy has an automatic close configured.
3. Check the strategies: `CloseOnFriday` and `CloseTime` (lock-type strategies), `TimeToStopTrade`,
   `TradingIntervals`. Compare on SharpTrader's clock; the Settings Validator does this row by row.
4. Warn at each stage. **Do not close anything.** Closing needs the user's explicit instruction, per position
   or per strategy, and `close_strategy_positions` only works on a running strategy.
5. After the deadline read the open orders again and state plainly: all closed, or which ticket is still open.
   A disconnected trade session at this point is CRITICAL: SharpTrader cannot close what it cannot reach.

## SharpTrader settings that can enforce a closure

| Setting | Where | Effect |
|---|---|---|
| `CloseOnMonday` ... `CloseOnSaturday` + `CloseTime` | lock-type strategies (general settings) | closes that strategy's positions at that time on that weekday |
| `TimeToStartTrade` / `TimeToStopTrade` | most strategies | window for new entries; does not close positions |
| `TradingIntervals` | per instrument on some strategies | windows for new entries |
| `set_strategy_trading false` | any strategy (write, needs approval) | no new entries; open positions stay managed |

Strategy types without a close-by-weekday setting have **no native control**: the Session Guardian's warnings
are the control, and that only works if the checks actually run.
