# Prop firm rules profile: the shared configuration

One **profile** = one prop firm + one challenge type + one phase + one account. A new phase, a funded account
or a second account is a **new profile**: rules differ between phases and you must never carry a rule over.

Files in this folder:
- `prop-firm-rules.schema.json`: JSON Schema (draft 2020-12).
- `rules-profile.template.json`: empty profile; every rule starts `UNVERIFIED` / `NOT_ANALYSED`, value `null`.
- `example-profile.synthetic.json`: a filled profile of an invented firm, to show the shapes. Not real rules.

Check any profile with `python3 scripts/propfirm_engine.py validate-profile --profile <file> --pretty`.

## The rule object

Every rule key holds the same object, so no rule can exist without its provenance:

```json
{ "value": null, "status": "UNVERIFIED", "unverified_reason": "NOT_FOUND",
  "source_ids": [], "source_locator": null, "verified_at": null, "note": null }
```

| status | Use it when | Requirements |
|---|---|---|
| `VERIFIED` | An **official** source retrieved today states the rule | `value` not null, at least one `source_ids` entry, `verified_at` |
| `NOT_APPLICABLE` | The official source says the firm has **no** such rule ("no time limit", "news trading allowed") | cite the source |
| `UNVERIFIED` | Everything else | `unverified_reason` |

| unverified_reason | Meaning | How checks treat it |
|---|---|---|
| `NOT_ANALYSED` | Not looked up yet | UNKNOWN |
| `NOT_FOUND` | Official sources were read and say nothing | WARNING: "no restriction found, confirm with the firm" |
| `AMBIGUOUS` | The wording allows two readings (keep the strictest as `value`, explain in `note`) | Calculated on the strictest reading, shown as provisional |
| `CONTRADICTORY` | Two official sources disagree (list both in `source_ids`) | same as AMBIGUOUS |
| `SECONDARY_SOURCE_ONLY` | Only a review site, forum or affiliate page says it | provisional |
| `STALE` | Verified once, the source has changed or the review is overdue | provisional |
| `USER_STATED` | The user told you, no document seen | provisional |

Any `UNVERIFIED` rule sets `manual_verification_required`. An account with one unverified rule is never
reported as fully compliant. Unknown values stay `null`: do not fill a "typical" number.

`source_locator` says where in the source (heading, FAQ question, clause number). Keep `note` to a short
paraphrase; do not paste long passages of the firm's text.

## Top-level fields

`schema_version` ("1.0"), `profile_id` (kebab-case, e.g. `firm-challenge-size-phase-acct1234`),
`profile_version` (1, 2, ...), `supersedes_profile_version`, `prop_firm`, `challenge_type`, `phase`,
`account_variant`, `platform`, `account_id` (**masked: last four characters only**), `sharptrader_sessions`
(session names from `list_sessions` that trade this account), `account_currency`, `challenge_started_at`
(ISO with offset), `rules_verified_at`, `next_rule_review_due`, `official_sources[]`,
`instrument_currency_map` (symbols whose name hides their currency, e.g. `{"US30": ["USD"]}`),
`unverified_items[]`, `change_log[]`.

`official_sources[]` entry: `id`, `url` (https, the firm's own domain), `title`, `type` (rules_page, faq,
terms, agreement, help_article, dashboard, support_reply), `document_version`, `published_or_updated`,
`retrieved_at`, `content_sha256` (hash of the page text you read, to detect later changes), `official` (true).

## Rule keys and value shapes

| Key | `value` shape |
|---|---|
| `starting_balance` | number |
| `profit_target` | `{amount, unit: percent\|currency, percent_of: starting_balance, requires_positions_closed}` |
| `daily_loss_limit` | `{amount, unit, percent_of: starting_balance \| day_start_balance \| day_start_equity \| day_start_higher_of_balance_equity}` |
| `daily_loss_method` | `{reference: day_start_balance \| day_start_equity \| day_start_higher_of_balance_equity \| starting_balance, measured_on: equity\|balance, breach_when: at_or_below\|below}` |
| `daily_reset_time` | `"HH:MM"` 24 h, local to the next key |
| `daily_reset_timezone` | IANA name, or fixed offset written `UTC+02:00` |
| `maximum_loss_limit` | `{amount, unit, percent_of: starting_balance}` |
| `drawdown_type` | `static` \| `trailing_intraday_equity` \| `trailing_eod_balance` \| `trailing_eod_equity` \| `trailing_closed_balance` |
| `maximum_loss_method` | `{measured_on: equity\|balance, trailing_lock: {type: none \| at_starting_balance \| at_starting_balance_plus, offset_amount, offset_unit}}` |
| `floating_pnl_treatment` | `{daily_loss: included\|excluded, max_loss: included\|excluded, profit_target: closed_only\|equity}` (must agree with the two `measured_on` fields) |
| `minimum_trading_days` | `{count, definition: day_with_trade_opened \| day_with_trade_closed \| day_with_any_trade_activity \| profitable_day_min_percent, min_profit_percent}` |
| `maximum_evaluation_duration` | `{days, unlimited, counted_from}` |
| `evaluation_deadline` | ISO instant with offset |
| `maximum_position_size` | `{max_lots_per_order, max_total_lots, per_symbol: {SYMBOL: {max_lots_per_order}}}` |
| `maximum_leverage` | `{default, by_asset_class: {fx, metals, indices, ...}}` as plain numbers (100 = 1:100) |
| `maximum_risk_per_trade` | `{amount, unit, percent_of: starting_balance \| current_balance \| current_equity}` |
| `maximum_open_positions` | `{max_positions, max_orders_per_day, max_pending_orders}` |
| `stop_loss_requirement` | `{required, must_be_at_broker, max_seconds_after_entry}` |
| `minimum_holding_time` | `{seconds, applies: every_trade \| share_of_trades, max_share_percent}` |
| `weekend_holding_allowed` | `{allowed, close_deadline: {weekday, time, timezone}, applies_to, exceptions[], pending_orders_must_be_cancelled, reopen_after}` |
| `overnight_holding_allowed` | `{allowed, close_deadline: {time, timezone, weekdays[]}, applies_to}` |
| `instrument_restrictions` | `{mode: allowlist \| blocklist \| none, symbols[], asset_classes[]}` |
| `expert_advisor_rules` | `{allowed: true \| false \| "conditional", conditions}` |
| `arbitrage_latency_rules` | `{policy: prohibited \| allowed \| conditional \| not_mentioned, text}` |
| `copy_trading_rules` | `{policy, between_own_accounts, from_third_parties, text}` |
| `hedging_rules` | `{same_account, across_accounts, across_firms}` each a policy |
| `inactivity_rule` | `{max_inactive_days}` |
| `payout_rules` | free object: first payout, frequency, split, conditions |
| `funded_account_differences` | list of plain sentences: what changes once funded |

List keys (each entry is a rule object with an `id` and its own fields instead of `value`):

| Key | Entry fields |
|---|---|
| `news_trading_rules` | `restricted`, `event_scope` (high_impact, high_and_medium_impact, firm_list, all), `event_list[]`, `window_before_seconds`, `window_after_seconds`, `restricted_actions[]` (open, close, hold, pending_order_execution, stop_loss_take_profit_execution), `affected_instruments` (currency_match, firm_list, all), `applies_to_phase[]`, `consequence`. A firm with no news rule gets one entry with `restricted: false` |
| `mandatory_close_times` | `label`, `weekdays[]`, `time`, `timezone`, `applies_to`, `includes_pending_orders` |
| `trading_session_restrictions` | `type` (allowed_window, blocked_window), `weekdays[]`, `start`, `end`, `timezone`, `applies_to` |
| `restricted_strategies` | `category` (see `strategy-classification.md`), `policy`, `conditions` |
| `consistency_rules` | `type` (max_best_day_profit_share, max_single_trade_profit_share, ...), `threshold_percent`, `evaluated_at`, `applies_to_phase[]` |
| `other_rules` | `title`, `text`: anything the keys above do not hold (IP/VPS rules, account limits, ...) |

**An empty list means "not analysed"**, never "the firm has no such rule". The engine reports UNKNOWN for
everything that depends on it (deadlines, permitted hours, consistency, prohibited strategies, news) and the
profile cannot be fully verified. So every list except `other_rules` ends in one of three states:

| The official sources... | Record |
|---|---|
| state rules | one entry per rule, each with its own status and sources |
| state that the firm has no such rule | one entry `{"id": "none", "status": "NOT_APPLICABLE", "source_ids": ["s1"], "note": "where it says so"}` |
| say nothing about it | one entry `{"id": "none", "status": "UNVERIFIED", "unverified_reason": "NOT_FOUND"}`: checks pass with a note, and the item goes on the list to confirm with the firm |

(For news, "no restriction" may also be a normal entry with `restricted: false`.)

## Versions and change detection

- Never overwrite a verified profile in place. Copy it, raise `profile_version`, set
  `supersedes_profile_version`, append to `change_log` (`changed_at`, `rule`, `old`, `new`, `source_id`).
- `python3 scripts/propfirm_engine.py diff-profiles --old v1.json --new v2.json` lists each changed rule, whether
  it is material, the SharpTrader settings it touches and the skills to re-run.
- A re-verification that changes only dates is not a rule change.

## Where profiles live

Profiles must outlive the conversation. Use, in this order: (1) the folder the user names for prop-firm files;
(2) the Claude Project's documents (`propfirm/profiles/<profile_id>.v<version>.json`); (3) hand the JSON to the
user as a file. Say where you saved it. Rolling state (peaks, day-start values, alert ledger) goes beside it as
`propfirm/state/<profile_id>.json`. Never put account numbers, balances or credentials into memory.
