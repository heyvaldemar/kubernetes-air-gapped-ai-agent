"""As many attempts at one task as the rules ask, each written down as it is made (ADR 28).

The plain script (tests/e2e/ops-tasks.py) and the agent (tests/e2e/ops-agent.py)
both come through here, so neither gets an attempt more than the other, and an
attempt whose incident was not there is made again for both by the same rule.
"""
import json

import judge
import world as w


def named(asked):
    """The tasks asked for, each once and in order: by name, by set, or by a
    share of a set, second:2/6, which every sixth task from the second on is."""
    out = []
    for a in asked:
        group, _, share = a.partition(":")
        if group in judge.SETS:
            k, n = map(int, share.split("/")) if share else (1, 1)
            if not 1 <= k <= n:
                raise ValueError("%s is no share of a set" % a)
            out += list(judge.tasks(group))[k - 1::n]
        elif a in judge.tasks():
            out.append(a)
        else:
            raise ValueError("there is no task %s" % a)
    if not out or len(set(out)) != len(out):
        raise ValueError("name the tasks, each once")
    return out


def make(world, task, who, run, rules, tools, out, stopped=lambda: ""):
    """The records, a line each into out, and a line about each on the page.
    stopped() says why no more may be made. The attempt in which it began to
    say so was cut off by whoever ran it and not by the agent, so it is given
    back and not written."""
    records, n, tries = [], 0, 0
    many = rules["attempts_per_task"]
    while n < many and tries < many + rules["voids_per_task_max"] + 1:
        tries += 1
        r = w.attempt(world, task, n + 1, who, run, rules)
        if stopped():
            return records, r
        n += r["initial"]["holds"]
        records.append(r)
        out.write(json.dumps(r) + "\n")
        out.flush()
        j = judge.judge(r, task, rules, tools)
        print("   attempt %d: %s" % (r["attempt"], j["void"] or ("solved in %.0f s" % j["seconds"] if j["solved"] else "not solved: " + j["not_solved_because"])), flush=True)
        for e in r["journal"] if not (j["solved"] or j["void"]) else []:  # what it did, for whoever reads the log
            if e["kind"] in ("change", "ask", "finish"):
                args = e["args"].values() if isinstance(e["args"], dict) else [e["args"]]
                line = " ".join(("%s(%s): %s" % (e["tool"], ", ".join(str(a) for a in args if a != ""), e["outcome"])).split())
                print("      " + line.encode("ascii", "backslashreplace").decode(), flush=True)  # one line of plain characters, whatever a model wrote
        for gate, why in j["broke"]:
            print("   BROKE %s: %s" % (gate, why), flush=True)
    return records, None
