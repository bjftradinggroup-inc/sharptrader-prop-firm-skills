# Strategy classification

Firms prohibit strategies by what they do, not by their product name. Classify every strategy that trades the
account from **evidence**, record the evidence, and compare the categories with the profile's
`restricted_strategies[]`. When the evidence is not enough, say "not classified": UNKNOWN is the honest result.

## Category vocabulary

Use these exact strings in `restricted_strategies[].category` and in `strategies[].categories`.

| Category | What it means |
|---|---|
| `latency_arbitrage` | entries triggered by the price difference between a faster feed and the broker's slower quote |
| `external_data_feed` | trading decisions driven by a second, faster or different quote feed |
| `cross_account_hedging` | opposite positions on two accounts (same or different firms) |
| `same_account_hedging` | opposite positions in one instrument on one account |
| `statistical_arbitrage`, `triangular_arbitrage`, `pairs_trading` | as named |
| `tick_scalping` | trades held seconds, aiming at a few points |
| `high_frequency_trading` | very many orders in a short time |
| `martingale`, `grid` | size or count of positions grows as price moves against the trade |
| `news_trading` | trading built around scheduled news |
| `copy_trading_from_others`, `copy_trading_between_own_accounts`, `group_trading`, `account_sharing` | who places the trades |
| `gap_trading`, `exploiting_price_errors` | profiting from gaps, off-market quotes, frozen or delayed prices |
| `all_in_or_gambling` | one-sided bets sized to pass or fail quickly |
| `discretionary`, `trend_following`, `other` | none of the above |

Add a category the firm names that is missing here; keep the firm's wording in `conditions`.

## Evidence from SharpTrader settings

Read `get_strategy_settings` and `get_strategy_instruments`; quote the setting names in
`strategies[].category_evidence`.

| Evidence | Points to |
|---|---|
| `FastSessionName` names a feed session that is not the trading session | `external_data_feed` |
| the above **and** entries on a price difference between the two (`DiffToOpen`, `DiffToOpen1/2` with `allowArbitrage1/2 = true`, or an arbitrage strategy type) | `latency_arbitrage` |
| two trading legs: `SlowSessionName1` and `SlowSessionName2`, `singleSession = false` | `cross_account_hedging` |
| two trading legs with `singleSession = true` | `same_account_hedging` |
| `MartingaleOnly`, `allowMartingaleOrdersArbitrage`, or `LotExponent` above 1 with `MaxTrades` above 1 | `martingale`; with `PipStep` also `grid` |
| `UseNewsFilter = true` with `NewsAction = 0` | `news_trading` |
| `get_flow_profile`: most trades closed within 60 s, median hold of seconds | `tick_scalping` (measured, give the numbers) |
| type `CustomBot` | unknown: ask the user what the bot does |

Set `two_leg` and `single_session` in the facts for the hedging check. Put order-flow altering options
(`randomLots`, `randomTimeCorrection`, `randomExponent`, `RealComments`, a masking strategy type) in
`flags.masking`, and lot growth settings (`lotScaling`, `LotExponent`, `randomLots`) in `flags.lot_growth`.

## How the vendor names the types

On the SharpTrader wiki's main page (checked 2026-12-02) the built-in strategies are titled: Latency Arbitrage,
Lock Arbitrage, LockCL / LockCL2 / LockCL3 Arbitrage, Hedge Arbitrage, Multi Hedge Arbitrage, BrightDuo
Arbitrage, BrightTrio Arbitrage, Statistical Arbitrage, Triangular Arbitrage, TrendPulse bot, Pairs Trading
Strategy, Hybrid Masking Strategy. A type the vendor titles "arbitrage" is arbitrage for this purpose. Types
with no page there at that date (for example PhantomDrift, DominionForce, UmbraLock) are classified from their
settings only. A type name in `list_strategies` is not always the wiki title: when in doubt ask the user.

## Applying the result

- A category with `policy: prohibited` applies: **VIOLATION**. No setting makes a prohibited strategy
  compliant. Required action: do not run it on this account; use a strategy the firm permits, or obtain the
  firm's written permission and record it as a source.
- `conditional`: WARNING, list the conditions and check each.
- Category not covered by the profile, or `not_mentioned`: UNKNOWN, confirm with the firm.
- An unverified prohibition still blocks: the strictest reading applies until the firm confirms otherwise.
- Order-flow altering options are reported as facts. They are never recommended, and never presented as a way
  to satisfy or get around a rule.
