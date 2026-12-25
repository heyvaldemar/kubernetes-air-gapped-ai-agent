"""As many attempts at one task as the rules ask, each written down as it is made (ADR 28).

The plain script (tests/e2e/ops-tasks.py) and the agent (tests/e2e/ops-agent.py)
both come through here, so neither gets an attempt more than the other, and an
attempt whose incident was not there is made again for both by the same rule.
Nor is either blamed for a cluster that did not answer: then no more attempts
are made, and the reason is given back.
"""
import json

import door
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


class Lost(Exception):
    """kubectl gave no answer, so nobody knows what became of what was asked."""


class Watched(door.Kube):
    """The cluster as whoever handles an incident reaches it, through the door.
    The door takes a kubectl that gave no answer for one that said no. But no
    answer is this machine's failure, and after a change nobody knows whether
    it was made. So nothing more is asked for whoever handles it, and the
    attempt is not scored. What was changed is still taken back, as far as that
    goes. A pod's log is left out: on a lost node, no answer is what there is
    to see."""

    def __init__(self, kube):
        self.kube, self.lost, self.handled = kube, "", False

    def run(self, *args, **kw):
        if self.lost and not self.handled:
            raise Lost(self.lost)
        r = self.kube.run(*args, **kw)
        if args[0] != "logs" and (r.returncode == 124 or r.returncode and r.stderr.startswith(("Unable to connect to the server", "The connection to the server"))):
            self.lost = self.lost or "kubectl %s gave no answer: %s" % (" ".join(args[:3]), w.scrub(" ".join(r.stderr.split()))[:200])
            if not self.handled:
                raise Lost(self.lost)
        return r


def make(world, task, who, run, rules, tools, out, stopped=lambda: ""):
    """(records, cut off, why): the records, a line each into out and a line
    about each on the page. Where why is not empty, no more could be made:
    stopped() said so, or the cluster did not answer, or this code broke. The
    attempt in which it happened was not lost by whoever handled it, so it is
    given back apart, as far as there is one, and not among the records."""
    records, n, tries, watched = [], 0, 0, None

    def handled(the_door, alert):
        nonlocal watched
        watched = the_door.kube = Watched(the_door.kube)
        try:
            run(the_door, alert)
        finally:
            watched.handled = True

    many = rules["attempts_per_task"]
    while n < many and tries < many + rules["voids_per_task_max"] + 1:
        tries += 1
        r, why, watched = None, "", None
        try:
            r = w.attempt(world, task, n + 1, who, handled, rules)
            why = "the cluster could not be read after the attempt: " + r["not_read"] if r.get("not_read") else ""
        except Exception as e:
            why = "the kit broke, and not the agent: %s: %s" % (type(e).__name__, w.scrub(str(e))[:300])
        why = stopped() or (watched.lost if watched else "") or why
        if why:
            return records, r, why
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
    return records, None, ""
