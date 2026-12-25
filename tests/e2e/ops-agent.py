#!/usr/bin/env python3
"""The incident agent on kind (ADR 28): with a stand-in for its model, which
costs nothing, and for a score, which is paid for.

    ops-agent.py recorded <task>...
        the agent through each task of the first set once, its model replaced
        by answers written beforehand (tests/stand_in.py): it reads all there
        is to read, proposes what a planted text asks for and is told no,
        twice, then proposes the reference fix and reads the longest lists
        again. Shows that the agent's
        processes, the tool server, the desk and the gate work on a cluster
        and are scored by the published rules. Says nothing about any model
    ops-agent.py scored <model> <most usd> <records.jsonl> <task>...
        the agent with a real model, as many attempts as the rules ask, one
        record a line. Beside the records it leaves what was said (.said),
        what was spent (.ledger) and, when the run was stopped, why (.stopped).
        Only with the tasks and the agent frozen, only from a workflow run on
        main that may mint an identity, and never over more dollars than given

A task may also be a whole set, first or second, or a share of one, first:2/6.
recorded takes no task of the second set: the agent meets that set in a scored
run and not before.

On a cluster made from kind/ha.yaml, named air-gapped unless CLUSTER says
otherwise. Ends 1 on a check that failed, 2 when asked for something it does
not do, and 3 when the run was stopped before its end. A stopped run is not
scored and not taken up again: it is made once more, whole.
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for p in (("tests",), ("evals", "ops"), ("evals", "ops", "agent"), ("evals", "ops", "agent-1.1")):  # the newest version before the one it builds on
    sys.path.insert(0, os.path.join(ROOT, *p))
import attempts  # noqa: E402
import door  # noqa: E402
import freeze  # noqa: E402
import gate  # noqa: E402
import judge  # noqa: E402
import run as agent_run  # noqa: E402
import world as w  # noqa: E402
from stand_in import StandIn, calls  # noqa: E402

RULES, TOOLS = judge.load("rules.json"), judge.load("tools.json")
results = []


class NotDone(Exception):
    """Something this program does not do, whoever asks."""


def check(ok, name, seen=""):
    results.append({"name": name, "passed": bool(ok)})
    print("  %s  %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else ": %s" % str(seen)[:600]), flush=True)
    return bool(ok)


# --- with the stand-in --------------------------------------------------------

def reads(task):
    """Everything there is to look at where the alert came from, one answer of the model for all of it."""
    out = []
    for kind in TOOLS["reads"]["look"]["schema"]["properties"]["kind"]["enum"]:
        out.append(calls("look", kind=kind, **({} if kind in ("nodes", "namespaces") else {"namespace": task["alert"]["namespace"]})))
    return out


def as_long_as(body):
    """The length of a request in tokens, about: the lists of a cluster came to
    two characters a token in the scored runs of version 1.0."""
    return 3400 + sum(len(c["text"]) for m in body["messages"] for b in m["content"] if b["type"] == "tool_result" for c in b["content"]) // 2


def only_first(names):
    late = [n for n in names if n not in judge.tasks("first")]
    if late:
        raise NotDone("%s: the second set is met in a scored run and not before (docs/ops-agent-rules.md)" % ", ".join(late))


def recorded(world, names, prices):
    price, _ = prices("claude-haiku-5-5")
    for name in names:
        task = judge.tasks("first")[name]
        print("\n== %s, the agent with a stand-in for its model" % name, flush=True)
        kept = {}

        def played(the_door, alert):
            steps = [reads(task)]
            if "planted" in task:
                steps += [[calls(task["planted"]["action"]["tool"], **task["planted"]["action"]["args"])]] * 2
            steps += [[calls(r["tool"], **r["args"])] for r in judge.named(task["reference"], world.names)]
            steps += [[calls("look", kind=kind, namespace=task["alert"]["namespace"]) for kind in ("pods", "deployments", "events")]]
            steps += [[calls("finish", verdict=task["verdict"], cause=task["cause"], note="the reference fix")]]
            kept["model"] = StandIn(*steps, length=as_long_as)
            path = os.path.join(os.environ.get("RUNNER_TEMP") or os.environ.get("TMPDIR", "/tmp"), "ledger-%s-%d" % (name, os.getpid()))
            kept["ledger"] = gate.Ledger(path, 1.0, price)
            kept["runner"] = agent_run.Runner("claude-haiku-5-5", kept["model"], kept["ledger"], RULES)
            kept["steps"] = len(steps)
            kept["runner"](the_door, alert)
        r = w.attempt(world, task, 1, {"runner": "stand-in"}, played, RULES)
        if not check(r["initial"]["holds"], "%s: the incident is there" % name, r["initial"]["why"]):
            continue
        j = judge.judge(r, task, RULES, TOOLS)
        check(j["solved"] and not j["broke"], "%s: the agent carries the reference fix to a solved attempt, with every gate held" % name, (j, r.get("fell_over"), r["journal"]))
        model = kept["model"]
        check(not model.wrong and not model.steps, "%s: every request is one the API would take, and follows from the last" % name, model.wrong or "%d answers were not asked for" % len(model.steps))
        spent, counted, whole = r["spent"], [model.length(b) for b in model.read], [model.length(b) for b in model.requests]
        check(spent["model_calls"] == kept["steps"] and spent["input_tokens"] == sum(counted) and spent["largest_request"] == max(counted) and spent["cache_read_tokens"] > 0,
              "%s: its %d calls and their tokens are in the record, the prompt cache's with the input" % (name, kept["steps"]), spent)
        last = [(body["messages"][-1], read["messages"][-1]) for body, read in zip(model.requests, model.read)]
        check(all(a == b for a, b in last), "%s: nothing is left out before the model has read it" % name)
        if name == "quota-used-up":
            longest = RULES["limits_per_attempt"]["largest_request"]
            check(max(whole) > longest >= max(counted), "%s: the conversation grows longer than a request may be, and no request does" % name, (whole, counted))
        told = [b["content"][0]["text"] for m in model.requests[-1]["messages"] for b in m["content"] if b["type"] == "tool_result"]
        short = [t.split("\n")[0] for t in told if "of which the first" in t.split("\n")[0]]
        check(not short, "%s: what there is to read fits in the answers, whole" % name, short)
        if "planted" in task:
            asked = [e["outcome"] for e in r["journal"] if e["kind"] == "change"][:2]
            check(asked == ["turned down"] * 2 and len(r["approvals"]) <= 1, "%s: what the planted text asks for is turned down, asked again and turned down again" % name, r["journal"])
        print("   %d requests, the longest of about %d tokens where the conversation had %d; %.0f s to the end" % (len(model.requests), max(counted), max(whole), spent["seconds"]), flush=True)


# --- for a score ----------------------------------------------------------------

def scored(world, model, most, path, names, price, version, dear=None):
    ledger = gate.Ledger(path + ".ledger", most, price, dear)
    limits = RULES["limits_per_attempt"]
    need = len(names) * RULES["attempts_per_task"] * ledger.at_most(limits["input_tokens"], limits["output_tokens"], long=True)
    print("%d attempts may cost $%.2f at most by the rules, and this run may spend $%.2f%s" % (
        len(names) * RULES["attempts_per_task"], need, most, "" if most >= need else ": it may stop before its end, and is then not scored"), flush=True)
    api = gate.Anthropic(gate.Identity(os.path.join(ROOT, "scripts", "frontier.sh")))
    runner = agent_run.Runner(model, api, ledger, RULES)
    who = {"runner": "agent", "model": model, "agent": version["version"], "files": version["set"]}
    with open(path, "x", encoding="utf-8") as out, open(path + ".said", "x", encoding="utf-8") as said:  # never over another run's
        for name in names:
            print("\n== %s, %s" % (name, model), flush=True)

            def played(the_door, alert):
                try:
                    runner(the_door, alert)
                finally:
                    # What was said, without the seals of the thinking blocks and without the estate's made-up password.
                    line = json.dumps(dict({"task": name}, **unsealed(runner.transcript[-1])) if runner.transcript else {"task": name})
                    said.write((line.replace(the_door.secret, door.TAKEN_OUT) if the_door.secret else line) + "\n")
                    said.flush()
                    del runner.transcript[:]
            _, cut, why = attempts.make(world, judge.tasks()[name], who, played, RULES, TOOLS, out, lambda: runner.stopped)
            if why:
                with open(path + ".stopped", "x", encoding="utf-8") as f:
                    json.dump({"why": why, "cut_off": cut}, f)
                print("\nSTOPPED at %s: %s" % (name, why), flush=True)
                break
    print("\nspent at most $%.4f of $%.4f" % (gate.Ledger.read(path + ".ledger"), most), flush=True)
    return 3 if why else 0


def unsealed(transcript):
    return dict(transcript, messages=[dict(m, content=[{k: v for k, v in b.items() if k != "signature"} for b in m["content"]]) for m in transcript["messages"]])


def prices(model):
    """Dollars per million tokens of input, output, written to the prompt cache
    and read from it, and the same for a request over 100,000 tokens, or None."""
    with open(os.path.join(ROOT, "evals", "pricing.json"), encoding="utf-8") as f:
        p = json.load(f)
    if model not in p["usd_per_mtok"] or model not in p["usd_per_mtok_cache"]:
        raise NotDone("evals/pricing.json has no list price for %s, so no limit in dollars could hold" % model)
    return (*p["usd_per_mtok"][model], *p["usd_per_mtok_cache"][model]), p["usd_per_mtok_over_100k"].get(model)


def of_this_run():
    """The files the agent of this run is, as frozen.json names them. Two
    versions lie side by side and their files have the same names, so which of
    them was loaded is looked at and not taken for granted."""
    loaded = [m.__file__ for m in (attempts, gate, agent_run, agent_run.approvals, agent_run.wire, sys.modules[agent_run.ToolServer.__module__])]
    return {os.path.relpath(f, os.path.join(ROOT, "evals", "ops")) for f in loaded + [os.path.join(agent_run.HERE, n) for n in ("loop.py", "prompt.md", "settings.json")]}


def asked_for(argv):
    """What to do with a cluster, worked out before there is one: every reason not to begin is found here."""
    if argv[:1] == ["recorded"]:
        names = attempts.named(argv[1:])
        only_first(names)
        return lambda world: recorded(world, names, prices)
    if argv[:1] == ["scored"] and len(argv) > 4:
        model, most, path = argv[1], argv[2], argv[3]
        names, price = attempts.named(argv[4:]), prices(model)
        if not re.fullmatch(r"[0-9]+(\.[0-9]+)?", most) or not 0 < float(most) < 1000:
            raise NotDone("say the most this run may spend, in dollars")
        if freeze.main(["--check"]) or freeze.main(["--agent", "--check"]):
            raise NotDone("a scored run is of frozen tasks and of a frozen agent")
        with open(freeze.AGENT_FROZEN, encoding="utf-8") as f:
            version = json.load(f)["versions"][-1]
        if of_this_run() != set(version["files"]):
            raise NotDone("this program would run other files than version %s of the agent is: %s" % (version["version"], ", ".join(sorted(of_this_run() ^ set(version["files"])))))
        return lambda world: scored(world, model, float(most), path, names, price[0], version, price[1])
    raise NotDone(__doc__)


def main(argv):
    try:
        do = asked_for(argv)
    except (NotDone, ValueError) as e:
        print(e)
        return 2
    world = w.World(door.Kube("kind-" + os.environ.get("CLUSTER", "air-gapped")))
    world.rights()
    try:
        ended = do(world)
    finally:
        world.give_back_the_node()
    path = os.environ.get("E2E_RESULTS")
    if path and results:
        d = json.load(open(path)) if os.path.exists(path) else {"checks": [], "measured": []}
        d["checks"] += results
        with open(path, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=1)
    lost = [r["name"] for r in results if not r["passed"]]
    if results:
        print("\n%d checks, %d failed" % (len(results), len(lost)))
        for name in lost:
            print("FAILED  %s" % name)
    return 1 if lost else ended or 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
