# News trading restrictions

## In the profile

Each `news_trading_rules[]` entry states, for the phase it applies to: `restricted` (true/false),
`event_scope`, `window_before_seconds`, `window_after_seconds`, `restricted_actions[]`, `affected_instruments`.

Points firms differ on, so each must be read from the source, never assumed:
- evaluation phases are often unrestricted while the funded phase is restricted, or the reverse;
- which events count (all high impact, or a published list);
- whether only **opening** is restricted, or also **closing**, and whether a stop-loss or take-profit that
  executes inside the window counts;
- whether holding a position through the event is allowed;
- the consequence: breach, or only the profit of those trades removed.

A firm with no restriction gets one entry with `restricted: false` (VERIFIED if the firm says so). An empty
list means "not analysed" and every news check returns UNKNOWN.

## The calendar SharpTrader has

`get_news`: this week's Forex Factory events, each with time, currency, impact, title, `enabled`, plus the
News tab options (`before`, `after` with their units, impact filters, `symbols_filter`).

- The list is **empty until loaded**. `eventCount: 0` means "cannot check", not "no news". Loading it is
  `refresh_news`: a write tool that replaces the list strategies use, so it needs the user's approval.
- It covers the current week only: on Friday you cannot see Monday's events.
- An event applies to "the symbols whose name contains its currency": USD events affect XAUUSD and EURUSD.
  Indices and other symbols without a currency in the name are **not** matched: list them in the profile's
  `instrument_currency_map`.
- If the firm restricts a published list of events, compare titles (`event_scope: firm_list`, `event_list[]`).

## Checking

`news-check --profile P.json --events E.json --now <localTime> --symbols XAUUSD,EURUSD [--state S.json]`
with `E.json` = `{"events": [...get_news events...], "sharptrader_filter": {"before_seconds", "after_seconds"}}`
(convert `before`/`after` to seconds using their units).

Per rule: `IN_RESTRICTED_WINDOW`, `WINDOW_APPROACHING` (within 30 minutes, internal), `CLEAR`,
`NOT_RESTRICTED` or `UNKNOWN`, the windows in UTC, the symbols and open positions affected, and whether
SharpTrader's own window is at least as wide as the rule.

## SharpTrader's news filter and its limits

| Setting | Meaning |
|---|---|
| `UseNewsFilter` (per strategy) | the strategy consults the news list |
| `NewsAction = 1` | "don't trade on news": no new trades inside the window |
| `NewsAction = 0` | "trade on news": trades **only** inside the window. With a news restriction this is the opposite of compliance |
| News tab `before` / `after` | the window around every enabled event |
| Event `enabled`, currency | which events and symbols the filter applies to |

Limits to state whenever they matter:
1. The filter stops **new entries** only. It does not close positions and does not stop a hidden stop or
   take-profit from executing inside the window. If the firm restricts exits, no setting covers it: the
   Session Guardian must warn before the window so the user can decide.
2. A filter with an empty or disabled event list does nothing.
3. SharpTrader resets every event's currency to ALL when it starts.
4. Manual trades and other software on the same account are outside the filter.
