# Control Center data file

The "SharpTrader — Prop Firm Challenge Control Center" page (`assets/control-center/index.html` in the
compliance-reporter skill) is a viewer. It reads one file beside it, `data/control-center.json`, and shows it as
a snapshot with its time. It never talks to SharpTrader itself, so a refresh means: read SharpTrader, run the
engine, write a new data file, publish it next to the page (page unchanged).

Rules for whoever writes the file:
- Only values read from SharpTrader in this run, engine outputs, and the stored rules profile. No example
  figures, no placeholders that look like data. A value that could not be read is `null` and has an UNKNOWN
  alert or a `data_gaps` entry.
- `data_time` = `get_overview.localTime` of the run. The page shows the age of the snapshot.
- Keep `alerts.history` and `automation.runs` from the previous file and append; do not rewrite the past.
- `automation.operational` is true only when scheduled tasks are registered **and** their last runs are recent.
- No account numbers, tokens or raw connection logs.

Top-level keys (schema 1):

| Key | Content |
|---|---|
| `schema`, `generated_at`, `generated_by`, `mode`, `data_time`, `engine_version` | provenance |
| `sharptrader` | `version`, `local_time`, `utc_offset`, `time_zone_label`, `allowed` |
| `account` | `linked`, `session`, `label`, `status` |
| `profile`, `profile_validation` | the rules profile as stored, and `validate-profile` output; `null` when none exists |
| `rule_catalog` | groups of `{key, label}` for the Rules tab |
| `checklist` | `{item, status, detail}` rows for the Overview |
| `sessions`, `strategies`, `other_strategies`, `open_positions` | normalised reads (shapes: `examples/settings-facts.synthetic.json`, `examples/state.synthetic.json`) |
| `news`, `performance` | `get_news` and `get_performance` / `get_flow_profile` figures with their read time |
| `matrix`, `risk`, `deadlines`, `news_check`, `progress` | engine outputs, unchanged |
| `preflight.evaluations` | engine `preflight` outputs kept for display |
| `reports` | `{id, type, title, status, period, generated_at, sections:[{title, lines[]}]}` or `{type, status, why}` |
| `alerts` | `active[]` (engine alert objects), `counts`, `history[]` |
| `automation` | `operational`, `summary`, `scheduler[]`, `tasks[]`, `runs[]`, `independent_monitor[]`, `capabilities[]`, `proposed_tools[]` |
