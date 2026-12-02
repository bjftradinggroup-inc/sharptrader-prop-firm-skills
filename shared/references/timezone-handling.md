# Timezone handling

Three clocks are in play. Mixing them is the commonest way to breach a time rule by an hour.

| Clock | Where it comes from | Used for |
|---|---|---|
| **Firm clock** | the profile: `daily_reset_timezone`, each deadline's own `timezone` | the daily reset, closure deadlines, trading days |
| **SharpTrader clock** | `get_overview.localTime` (ISO with offset) | every time-of-day setting in SharpTrader (`CloseTime`, `TimeToStartTrade`, `TimeToStopTrade`, `TradingIntervals`), `from`/`to` without an offset, `period=today/week/month` |
| **UTC** | computed | comparing the two |

Rules:

1. Take "now" from `get_overview.localTime`, with its offset. Never use a time without an offset.
2. Convert through the engine, not by hand:
   - `day-window --profile P.json --now <localTime>`: the firm's current day, minutes to the reset, clock changes ahead.
   - `deadlines --profile P.json --now <localTime> --sharptrader-offset <+HH:MM> [--state S.json]`: each deadline in UTC, firm time and SharpTrader time.
3. Record the firm's timezone exactly as the firm states it:
   - "midnight CET/CEST" is an IANA zone that follows European clock changes (for example `Europe/Prague`).
   - "5 PM New York" / "5 PM EST/EDT" is `America/New_York` with time `17:00`.
   - "00:00 server time (GMT+2 / GMT+3)": server time that follows the *US* clock-change dates is 17:00 New
     York; one that follows the *European* dates is midnight in an EET zone. For about three weeks a year the
     two differ by an hour. If the firm does not say which, the rule is `UNVERIFIED` / `AMBIGUOUS`.
   - A fixed offset with no clock changes is written `UTC+02:00`. Do not use `Etc/GMT-2` style names (their
     sign is inverted).
   - An abbreviation alone ("EST", "CET", "server time") is not enough: confirm with the firm.
4. Clock changes: `deadlines` lists every offset change in the next 21 days. A SharpTrader time setting is a
   fixed time on the host clock, so a firm deadline in a zone with summer time moves by one hour against it
   twice a year. A `CloseTime` that was compliant in winter can be late in summer.
5. The SharpTrader host's `timeZone` is a Windows display name, not an IANA zone: you know its current offset
   only. If that host observes summer time, its own settings shift too. A host on UTC removes one moving part;
   suggest it, do not change it.
6. Trading days are counted on the firm clock. A trade opened at 23:30 UTC can belong to the next firm day.
7. A day is not always 24 hours: it is 23 or 25 hours on clock-change days. Use the engine's `start` / `end`.
8. Broker server time is not exposed by MCP. If a rule is written in broker server time, ask for the zone.

Missing Python timezone data (Windows): `pip install tzdata`, or use fixed offsets.
