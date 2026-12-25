#!/usr/bin/env python3
"""The tasks, the rules and the code that judges, written down by hash before a run (ADR 28).

    freeze.py --check
        ends 1 when a file is not what the newest version in frozen.json says
    freeze.py --new 1.1 "why it changed"
        a new version, of the files as they are now
    freeze.py --agent --check, freeze.py --agent --new 1.1 "why it changed"
        the same for the agent: its prompt, its settings, its loop and what
        stands around it (agent/frozen.json)

Every record carries the hash of the whole set, and score.py scores no
record made under another. So nobody, the author included, can see a run's
result and then move the rule it was judged by without the version saying so.
What this cannot see is a version rewritten in place: git's history can.

The agent is frozen apart from the rules, because it is not what judges: a
new prompt is another agent under the same rules, and the script's score
stands. Every record of an agent's run names the agent's version in who, so
score.py takes no run made with two of them.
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
AGENT_FROZEN = os.path.join(HERE, "agent", "frozen.json")
AGENT_FILES = tuple("agent/" + n for n in ("prompt.md", "settings.json", "loop.py", "tool_server.py", "approvals.py", "gate.py", "run.py", "wire.py")) + ("attempts.py",)


def now(names=FILES):
    files = {}
    for name in names:
        with open(os.path.join(HERE, name), "rb") as f:
            files[name] = hashlib.sha256(f.read()).hexdigest()
    return files, hashlib.sha256("".join("%s  %s\n" % (files[n], n) for n in sorted(files)).encode()).hexdigest()


def main(argv):
    agent = argv[:1] == ["--agent"]
    argv, path = argv[agent:], AGENT_FROZEN if agent else FROZEN
    files, whole = now(AGENT_FILES if agent else FILES)
    book = {"_why": "What the agent is, by hash, newest version last (evals/ops/freeze.py --agent)." if agent
            else "What a run is judged by, by hash, newest version last (evals/ops/freeze.py).", "versions": []}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            book = json.load(f)
    if argv == ["--check"] and not book["versions"]:
        print("nothing was frozen yet")
        return 1
    if argv == ["--check"]:
        last = book["versions"][-1]
        moved = sorted(n for n in set(files) | set(last["files"]) if files.get(n) != last["files"].get(n))
        names = [v["version"] for v in book["versions"]]
        if moved or last["set"] != whole:
            print("%s changed since version %s was frozen; a change is a new version: python3 evals/ops/freeze.py %s--new <version> <why>" % (", ".join(moved) or "the set", last["version"], "--agent " * agent))
            return 1
        if len(set(names)) != len(names) or any(not v["why"].strip() for v in book["versions"]):
            print("%s names a version twice, or one with no reason" % os.path.relpath(path, HERE))
            return 1
        print("%d files %sare version %s as frozen on %s" % (len(files), "of the agent " * agent, last["version"], last["date"]))
        return 0
    if len(argv) == 3 and argv[0] == "--new" and argv[2].strip():
        if argv[1] in [v["version"] for v in book["versions"]]:
            print("version %s is taken" % argv[1])
            return 1
        book["versions"].append({"version": argv[1], "date": time.strftime("%Y-%m-%d", time.gmtime()), "why": argv[2], "set": whole, "files": files})
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps(book, indent=1) + "\n")
        print("version %s: %s" % (argv[1], whole[:12]))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
