#!/usr/bin/env python3
"""Copy the canonical shared files into every skill.

Each skill folder must work on its own, yet all eight must use the same rules, formulas and tool notes.
The single source is shared/ (references, scripts, ground-rules.md) plus control-center/. This script copies
them into skills/*/ and records a hash manifest.  --check changes nothing and exits 1 on any drift.
"""
import hashlib, json, os, shutil, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHARED, SKILLS = os.path.join(ROOT, "shared"), os.path.join(ROOT, "skills")
START, END = "<!-- ground-rules:start -->", "<!-- ground-rules:end -->"
EXTRA = {"prop-firm-compliance-reporter": [("control-center/index.html", "assets/control-center/index.html")]}


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def tree(base):
    out = {}
    for d, _dirs, files in os.walk(base):
        for f in files:
            if f.endswith(".pyc") or "__pycache__" in d:
                continue
            full = os.path.join(d, f)
            out[os.path.relpath(full, base).replace(os.sep, "/")] = sha(full)
    return out


def main(check=False):
    problems = []
    with open(os.path.join(SHARED, "ground-rules.md"), encoding="utf-8") as fh:
        ground = fh.read().strip()
    canon = {sub: tree(os.path.join(SHARED, sub)) for sub in ("references", "scripts")}
    for skill in sorted(os.listdir(SKILLS)):
        sdir = os.path.join(SKILLS, skill)
        if not os.path.isdir(sdir):
            continue
        for sub in ("references", "scripts"):
            dest = os.path.join(sdir, sub)
            if check:
                if not os.path.isdir(dest) or tree(dest) != canon[sub]:
                    problems.append("%s/%s differs from shared/%s" % (skill, sub, sub))
            else:
                shutil.rmtree(dest, ignore_errors=True)
                shutil.copytree(os.path.join(SHARED, sub), dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for src, dst in EXTRA.get(skill, []):
            s, d = os.path.join(ROOT, src), os.path.join(sdir, dst)
            if check:
                if not os.path.isfile(d) or sha(d) != sha(s):
                    problems.append("%s/%s differs from %s" % (skill, dst, src))
            else:
                os.makedirs(os.path.dirname(d), exist_ok=True)
                shutil.copyfile(s, d)
        md = os.path.join(sdir, "SKILL.md")
        with open(md, encoding="utf-8") as fh:
            text = fh.read()
        if START not in text or END not in text:
            problems.append("%s/SKILL.md has no ground-rules markers" % skill)
            continue
        head, rest = text.split(START, 1)
        _old, tail = rest.split(END, 1)
        new = head + START + "\n" + ground + "\n" + END + tail
        if new != text:
            if check:
                problems.append("%s/SKILL.md ground rules differ from shared/ground-rules.md" % skill)
            else:
                with open(md, "w", encoding="utf-8") as fh:
                    fh.write(new)
    if not check:
        manifest = {"note": "Written by tools/sync_shared.py. Edit files in shared/, never the copies in skills/.",
                    "ground_rules_sha256": hashlib.sha256(ground.encode("utf-8")).hexdigest(), "files": canon}
        with open(os.path.join(SHARED, "MANIFEST.json"), "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=1, sort_keys=True)
            fh.write("\n")
    for p in problems:
        print("DRIFT:", p)
    print("sync %s: %d skills, %d shared files each" % ("check" if check else "done", len([s for s in os.listdir(SKILLS) if os.path.isdir(os.path.join(SKILLS, s))]),
                                                         sum(len(v) for v in canon.values())))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main("--check" in sys.argv))
