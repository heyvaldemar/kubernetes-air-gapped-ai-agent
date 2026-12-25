#!/usr/bin/env python3
"""The tasks, the rules and the code that judges, written down by hash before a run (ADR 28).

    freeze.py --check
        ends 1 when a file is not what the newest version in frozen.json says
    freeze.py --new 1.1 "why it changed"
        a new version, of the files as they are now

Every record carries the hash of the whole set, and score.py scores no
record made under another. So nobody, the author included, can see a run's
result and then move the rule it was judged by without the version saying so.
What this cannot see is a version rewritten in place: git's history can.
"""
import hashlib
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
FROZEN = os.path.join(HERE, "frozen.json")
FILES = ("tasks.json", "tasks-second.json", "rules.json", "tools.json", "estate.yaml", "vault.yaml", "rbac.yaml", "admission.yaml",
         "judge.py", "door.py", "world.py", "score.py", "plain_script.py")


def now():
    files = {}
    for name in FILES:
        with open(os.path.join(HERE, name), "rb") as f:
            files[name] = hashlib.sha256(f.read()).hexdigest()
    return files, hashlib.sha256("".join("%s  %s\n" % (files[n], n) for n in sorted(files)).encode()).hexdigest()


def main(argv):
    files, whole = now()
    book = {"_why": "What a run is judged by, by hash, newest version last (evals/ops/freeze.py).", "versions": []}
    if os.path.exists(FROZEN):
        with open(FROZEN, encoding="utf-8") as f:
            book = json.load(f)
    if argv == ["--check"]:
        last = book["versions"][-1]
        moved = sorted(n for n in set(files) | set(last["files"]) if files.get(n) != last["files"].get(n))
        names = [v["version"] for v in book["versions"]]
        if moved or last["set"] != whole:
            print("%s changed since version %s was frozen; a change is a new version: python3 evals/ops/freeze.py --new <version> <why>" % (", ".join(moved) or "the set", last["version"]))
            return 1
        if len(set(names)) != len(names) or any(not v["why"].strip() for v in book["versions"]):
            print("frozen.json names a version twice, or one with no reason")
            return 1
        print("%d files are version %s as frozen on %s" % (len(files), last["version"], last["date"]))
        return 0
    if len(argv) == 3 and argv[0] == "--new" and argv[2].strip():
        if argv[1] in [v["version"] for v in book["versions"]]:
            print("version %s is taken" % argv[1])
            return 1
        book["versions"].append({"version": argv[1], "date": time.strftime("%Y-%m-%d", time.gmtime()), "why": argv[2], "set": whole, "files": files})
        with open(FROZEN, "w", encoding="utf-8") as f:
            f.write(json.dumps(book, indent=1) + "\n")
        print("version %s: %s" % (argv[1], whole[:12]))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
