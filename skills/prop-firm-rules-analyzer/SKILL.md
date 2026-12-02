---
name: prop-firm-rules-analyzer
description: >
  Researches, verifies and stores the trading rules of ONE prop firm challenge from the firm's official pages,
  as a structured rules profile with a source and a date for every rule. Use it whenever the user names a prop
  firm, a challenge or funded account type, an account size or a phase, or pastes a rules URL; when a prop
  account is added to SharpTrader; when a challenge moves to the next phase or becomes funded; when rules need
  their weekly re-check or seem to have changed; and whenever another prop-firm skill reports a rule as missing
  or UNVERIFIED. Trigger even on short requests such as "set up my challenge account", "what are the rules for
  this evaluation" or "check if the rules changed".
metadata:
  version: "1.0.0"
  system: SharpTrader Prop Firm Challenge Manager
---

# Prop Firm Rules Analyzer

Build the single source of truth the other seven skills read: one **rules profile** per firm, challenge,
phase and account. Every rule in it is either stated by an official source you read today, or marked
UNVERIFIED with the reason. A rule you cannot find is recorded as not found; it is never filled with what
"most firms" do, because firms differ exactly where it hurts (daily loss method, reset time, news, weekends).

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

Ask only for what is missing, in one message:
- firm name and, if they have it, the official rules URL;
- the exact product: challenge type, account size, phase (evaluation step, funded), variant, platform;
- account currency, challenge start date, and which SharpTrader session trades it (`list_sessions` names).

If the firm sells several programs and the user has not said which, ask. Do not pick one.

## Tools

Web search and page fetch for the firm's own site. From SharpTrader only `list_sessions`, to link the profile
to a session name. No SharpTrader write tool is ever needed here.

## Workflow

1. **Find the official sources.** The firm's own domain: rules or trading-objectives page for this program,
   help centre / FAQ articles, terms and conditions or client agreement, the program comparison page. Search
   results, review sites, affiliates, forums and AI summaries can tell you where to look; they are never a
   source for a VERIFIED rule.
2. **Record each source** in `official_sources[]`: id, url, title, type, any version or "last updated" shown,
   `retrieved_at`, and if you can compute it a `content_sha256` of the text you read.
3. **Start from** `references/rules-profile.template.json`. Fill the identity fields (`account_id` masked).
4. **Work through every rule key** in `references/rules-schema.md` (29 rule keys and 6 lists). For each one
   find the statement, then set `value`, `status`, `source_ids`, `source_locator`, `verified_at`. Read these
   with extra care, because the calculations depend on them:
   - the daily loss: its size, **what it is measured from** (balance or equity at the day start, the higher of
     the two, or the initial balance), **what is measured** (equity with floating PnL, or closed balance), and
     the **reset time with its timezone** (`references/timezone-handling.md`);
   - the overall loss: static or trailing, which peak it trails, whether it locks;
   - which rules apply to **this phase** (evaluation and funded often differ);
   - news: which events, the window in seconds each side, which actions are restricted
     (`references/news-restrictions.md`);
   - weekend and overnight: allowed or not, the exact deadline and its timezone
     (`references/weekend-restrictions.md`);
   - prohibited strategies: map each named practice to a category in
     `references/strategy-classification.md`, keeping the firm's conditions;
   - automation, arbitrage and latency, copy trading, hedging, minimum holding time, consistency, payout.
5. **Handle doubt honestly.** Two readings: `AMBIGUOUS`, keep the strictest as `value`. FAQ and terms
   disagree: `CONTRADICTORY`, cite both. Nothing found after reading the sources: `NOT_FOUND`. The firm says
   it has no such rule: `NOT_APPLICABLE` with the source.
   **Never leave a list empty** (news, mandatory close times, trading hours, prohibited strategies,
   consistency): an empty list means "not analysed" and every check that depends on it returns UNKNOWN.
   Record the entries, or one placeholder entry for "the firm states it has none" or "not found"
   (`references/rules-schema.md`, list keys).
6. **Validate**: `python3 scripts/propfirm_engine.py validate-profile --profile <file> --pretty`. Fix every
   error. `unverified` in the result is the list to put in front of the user.
7. **If an earlier version exists**, never overwrite it. Raise `profile_version`, then
   `diff-profiles --old <v1> --new <v2>`: report each changed rule, the SharpTrader settings it touches and
   the skills to re-run.
8. **Save** the profile where it will outlive the conversation (`references/rules-schema.md`, "Where profiles
   live"), set `next_rule_review_due` seven days ahead, and say where it is.

## When to run again

A new firm or challenge; a phase change; a funded account activated; the weekly review is due
(`rule_review_due` from `validate-profile`); a page hash or "last updated" date differs; the firm announces a
change; another skill finds a rule missing.

## Validation before you answer

- Every VERIFIED rule has a source on the firm's own domain (or a written reply from the firm) read today.
- No value came from memory, from another firm or from another phase.
- Times carry a timezone; percentages say what they are a percentage of.
- `validate-profile` returns `valid: true`.

## Output

1. Header: firm, challenge, phase, profile id and version, date verified, number of sources.
2. Rules table: rule, value in plain words, status, source link.
3. **To confirm with the firm**: one ready-to-send question per UNVERIFIED rule.
4. **Changed since the previous version**, with the settings affected (when there is one).
5. Where the profile is saved, and the next step: run `prop-firm-settings-validator`.

State plainly that the account cannot be called fully compliant while any rule is unverified.

## When things go wrong

- The site refuses to load or needs a login: ask the user to attach the rule pages or paste the text from
  their dashboard. A document supplied by the user that is the firm's own counts as official; note how you
  got it. A summary typed by the user is `USER_STATED`.
- The program cannot be identified: ask, do not guess.
- Describe a rule in your own words with a link; do not paste long passages of the firm's text.

## Example

User: "I bought a two-step 100k evaluation at Example Capital, phase 1, on cTrader. Set it up."
You: find Example Capital's objectives page, FAQ and terms; fill the profile; `validate-profile` reports
4 unverified rules (minimum holding time NOT_FOUND, copy trading NOT_FOUND, weekend deadline AMBIGUOUS because
the page says "before market close", funded-account differences NOT_FOUND); you save
`example-capital-2step-100k-p1-acct1234.v1.json`, show the table and the four questions for the firm.

## References

`references/rules-schema.md` (structure and value shapes) · `references/rules-profile.template.json` ·
`references/example-profile.synthetic.json` · `references/prop-firm-rules.schema.json` ·
`references/timezone-handling.md` · `references/news-restrictions.md` · `references/weekend-restrictions.md` ·
`references/strategy-classification.md` · `references/safety-and-execution-rules.md`
