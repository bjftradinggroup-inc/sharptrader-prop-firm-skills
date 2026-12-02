# Adding a prop firm, a challenge or an account

Nothing in the skills is specific to one firm. A firm exists for the system only as a **rules profile**.

## A new firm or a new challenge

1. Tell Claude: the firm, the exact program (type, size), the phase, the platform, the account currency, the
   start date, and which SharpTrader session trades the account. A link to the official rules page helps.
   Example: "Set up Example Capital, two-step 100k, phase 1, cTrader, USD, started 23 November, session PropAcct."
2. `prop-firm-rules-analyzer` reads the firm's own pages (rules, FAQ, terms), fills
   `rules-profile.template.json`, records each source with its date, and validates the result.
3. Read the list **To confirm with the firm**. Every item there is a rule the official pages did not settle.
   Send the questions to the firm's support; when the answer arrives, tell Claude and it records the reply as a
   source and marks the rule VERIFIED. Until then the account is never reported as fully compliant.
4. Say where to keep the profile (a folder, the Claude Project, or a downloaded file).
5. Ask for `prop-firm-settings-validator`. Fix or accept each row of the matrix; changes in SharpTrader are
   made only on your instruction.
6. Decide on monitoring: which scheduled checks you want (`docs/AUTOMATION.md`), and where alerts should go.

## The next phase, or the funded account

Rules change between phases (targets, news rules, weekend rules, consistency, payout). Say "phase 2 started"
or "the account is funded": the analyzer builds a **new profile** for that phase from the official sources and
compares it with the previous one. It lists every rule that differs and the SharpTrader settings to re-check.

## A second account at the same firm

One profile per account. Copying the first profile is allowed only as a starting draft: the analyzer still
re-reads the sources, because sizes, variants and purchase dates can carry different terms.

## When the firm changes its rules

Run the analyzer weekly (or let a scheduled task do it). It compares the pages with the stored hashes and
values, raises `profile_version`, shows what changed, and names the settings and skills affected. Old versions
are kept.

## Representing a rule that does not fit the schema

- A new prohibited practice: add an entry to `restricted_strategies` with a new `category` string and the
  firm's wording in `conditions`.
- Anything else: an entry in `other_rules` (`title`, `text`, source). It will be shown and cited, though no
  calculation uses it. If it needs calculating, extend `shared/scripts/propfirm_engine.py`, add a test with a
  synthetic profile in `tests/test_engine.py`, then run `tools/sync_shared.py` and `tools/validate_plugin.py`.
- A drawdown method the engine does not have: do not approximate it with a similar one. Mark the rule
  `AMBIGUOUS`, note the method in `note`, use the firm dashboard's floors (`firm_reported`), and add the method
  to the engine with tests.

## Removing an account

Stop its scheduled tasks, archive the profile and the rolling state. Nothing in SharpTrader needs to change.
