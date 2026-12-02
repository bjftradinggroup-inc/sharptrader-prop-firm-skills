#!/usr/bin/env python3
"""Validate the plugin: structure, skill metadata, shared-file consistency, JSON documents, engine, tests.
Run from anywhere:  python3 tools/validate_plugin.py [--no-tests]"""
import json, os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sync_shared  # noqa: E402

EXPECTED = ["prop-firm-rules-analyzer", "prop-firm-settings-validator", "prop-firm-risk-guardian", "prop-firm-session-guardian",
            "prop-firm-trade-preflight", "prop-firm-performance-tracker", "prop-firm-compliance-reporter", "prop-firm-violation-alerts"]
SECTIONS = ["## Ground rules", "## Inputs", "## Workflow", "## Validation before you answer", "## Output", "## When things go wrong", "## Example", "## References"]
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))


def frontmatter(text):
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        return None, text
    fm, key = {}, None
    for line in m.group(1).split("\n"):
        k = re.match(r"^([A-Za-z_]+):\s*(.*)$", line)
        if k and not line.startswith(" "):
            key = k.group(1)
            fm[key] = k.group(2).strip().lstrip(">").strip()
        elif key and line.startswith(" "):
            fm[key] = (fm[key] + " " + line.strip()).strip()
    return fm, text[m.end():]


def main():
    pj = os.path.join(ROOT, ".claude-plugin", "plugin.json")
    try:
        with open(pj, encoding="utf-8") as fh:
            manifest = json.load(fh)
        check("plugin.json is valid JSON", True)
        check("plugin name is kebab-case", re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", manifest.get("name", "")), manifest.get("name"))
        check("plugin version is semver", re.fullmatch(r"\d+\.\d+\.\d+", manifest.get("version", "")), manifest.get("version"))
    except Exception as exc:
        check("plugin.json is valid JSON", False, str(exc))
    found = sorted(d for d in os.listdir(os.path.join(ROOT, "skills")) if os.path.isdir(os.path.join(ROOT, "skills", d)))
    check("exactly the eight expected skills", found == sorted(EXPECTED), ", ".join(found))
    for s in EXPECTED:
        base = os.path.join(ROOT, "skills", s)
        md = os.path.join(base, "SKILL.md")
        if not os.path.isfile(md):
            check("%s: SKILL.md exists" % s, False)
            continue
        with open(md, encoding="utf-8") as fh:
            text = fh.read()
        fm, body = frontmatter(text)
        check("%s: frontmatter name matches folder" % s, fm and fm.get("name") == s, (fm or {}).get("name"))
        desc = (fm or {}).get("description", "")
        check("%s: description present, under 1024 chars, no angle brackets" % s, 80 < len(desc) <= 1024 and "<" not in desc and ">" not in desc, "%d chars" % len(desc))
        words = len(body.split())
        check("%s: body under 3000 words" % s, words < 3000, "%d words" % words)
        missing = [h for h in SECTIONS if h not in body]
        check("%s: required sections present" % s, not missing, ", ".join(missing))
        refs = set(re.findall(r"`((?:references|scripts|assets)/[A-Za-z0-9_./-]+)`", body))
        refs = {r.split(" ")[0] for r in refs}
        gone = [r for r in sorted(refs) if not os.path.exists(os.path.join(base, r))]
        check("%s: every referenced file exists (%d)" % (s, len(refs)), not gone, ", ".join(gone))
        check("%s: has the engine" % s, os.path.isfile(os.path.join(base, "scripts", "propfirm_engine.py")))
    check("shared files identical in all skills", sync_shared.main(check=True) == 0)
    for d, _dirs, files in os.walk(ROOT):
        for f in files:
            if f.endswith(".json"):
                try:
                    with open(os.path.join(d, f), encoding="utf-8") as fh:
                        json.load(fh)
                except Exception as exc:
                    check("JSON parses: %s" % os.path.relpath(os.path.join(d, f), ROOT), False, str(exc))
    check("every JSON file parses", all(ok for n, ok, _ in results if n.startswith("JSON parses")))
    try:
        import jsonschema
        ref = os.path.join(ROOT, "shared", "references")
        with open(os.path.join(ref, "prop-firm-rules.schema.json"), encoding="utf-8") as fh:
            schema = json.load(fh)
        jsonschema.Draft202012Validator.check_schema(schema)
        v = jsonschema.Draft202012Validator(schema)
        for name in ("rules-profile.template.json", "example-profile.synthetic.json"):
            with open(os.path.join(ref, name), encoding="utf-8") as fh:
                errs = list(v.iter_errors(json.load(fh)))
            check("schema accepts %s" % name, not errs, "; ".join(e.message for e in errs[:3]))
    except ImportError:
        check("JSON Schema check", True, "skipped: jsonschema not installed")
    eng = os.path.join(ROOT, "shared", "scripts", "propfirm_engine.py")
    out = subprocess.run([sys.executable, eng, "--version"], capture_output=True, text=True)
    check("engine runs", out.returncode == 0, out.stdout.strip())
    with open(eng, encoding="utf-8") as fh:
        src = fh.read()
    banned = [w for w in ("import socket", "import urllib", "import requests", "http.client", "subprocess") if w in src]
    check("engine has no network or process access", not banned, ", ".join(banned))
    if "--no-tests" not in sys.argv:
        out = subprocess.run([sys.executable, os.path.join(ROOT, "tests", "test_engine.py")], capture_output=True, text=True)
        tail = (out.stderr.strip().split("\n") or [""])[-1]
        m = re.search(r"Ran (\d+) tests", out.stderr)
        check("unit tests pass", out.returncode == 0, "%s tests, %s" % (m.group(1) if m else "?", tail))
    bad = [r for r in results if not r[1]]
    for name, ok, detail in results:
        if name.startswith("JSON parses") and ok:
            continue
        print("%s  %s%s" % ("PASS" if ok else "FAIL", name, (" [%s]" % detail) if detail else ""))
    print("\n%d checks, %d failed" % (len(results), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
