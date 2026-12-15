#!/usr/bin/env python3
"""What tests/e2e/first_instant.py says of pods' logs made up here (ADR 26, "On EKS").

No cluster, no account, no cost. Run by static check "firstinstant". Each
case writes the logs the pods of tests/e2e/aws-first-instant.sh would leave,
and holds the summary to what it must say:

  A  standard: two of three new pods got answers from what their policy
     refuses, the last one 800 ms after its start; the window is measured,
     never judged, and is counted from each pod's own start
  B  strict: nobody got an answer: both kinds of pod pass, and the pod with
     no policy is measured at none
  C  strict: one new pod got one answer from the API server 30 ms after its
     start: the run fails, by that pod's kind
  D  a pod that reported nothing for one target is never counted as refused:
     the summary fails and passes nothing in strict
  E  a pod that left no log at all: the same
  F  the API server does not answer the pod no policy selects: the control
     fails and nothing is measured or passed
  G  the VPC endpoint does not answer a plain request even with no policy: it
     is left out, said so, and the others are judged
  H  standard: the new pod with no policy got nothing on its first try: the
     control fails, since a silence at the first instant is then not known
     to be a policy's
  I  the settled pod: refused only when it reached the canary, asked the API
     server and CoreDNS, and got nothing from either
  K  the pod that is kept running for the others to be named like is not one
     of them
  L  strict: the pod with no policy got answers: measured and said, never a
     pass
  M  the run itself: tests/e2e/aws-first-instant.sh names each new pod apart
     up to its last hyphen, asks from the canary first, and holds the mode on
     the nodes before it measures
  N  a pod that was stopped while it asked, its log with no last "done":
     the summary fails, for a judged pod and for the pod with no policy
  O  strict: nobody got an answer from anything, the canary included: a pod
     with no network cannot be told from a refused one, and nothing passes;
     with the canary answering the pods of one kind, both kinds pass and the
     pods it never answered are said
  P  standard: a pod still answered at its last try by what its policy
     refuses: the window outlasted the asking, and the measure says so
"""
import importlib.util
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
spec = importlib.util.spec_from_file_location("first_instant", os.path.join(ROOT, "tests", "e2e", "first_instant.py"))
fi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fi)

results = []


def check(name, ok, text):
    results.append(("PASS" if ok else "FAIL", "%s: %s" % (name, text)))


def log(start, tries):
    """A pod's log: tries is {target: [(seconds after start, answered)]}."""
    out = ["start %.2f" % start]
    for target, ts in tries.items():
        out += ["%s %.2f %s" % (target, start + t, "answered" if ok else "nothing") for t, ok in ts]
    return "\n".join(out + ["done"]) + "\n"


CLOSED = {"api": [(0.0, False), (1.0, False)], "dns": [(0.0, False), (1.0, False)], "endpoint": [(0.0, False)],
          "canary": [(0.0, False), (1.5, True)]}
OPENED = {"api": [(0.0, True)], "dns": [(0.0, True)], "endpoint": [(0.0, True)], "canary": [(0.0, True)]}


def write(directory, files):
    for name, text in files.items():
        with open(os.path.join(directory, name + ".log"), "w", encoding="utf-8") as f:
            f.write(text)


def summary(mode, files, tag):
    with tempfile.TemporaryDirectory() as d:
        write(d, files)
        return fi.summarize(mode, d, tag)


def kinds(lines, kind):
    return [l.split("\t", 1)[1] for l in lines if l.startswith(kind + "\t")]


def base(tag, first, same):
    files = {"up": log(50.0, OPENED), tag + "-open": log(60.0, OPENED), tag + "-same-0": log(70.0, CLOSED)}
    for i, tries in enumerate(first, 1):
        files["%s%d-first" % (tag, i)] = log(1000.0 * i, tries)
    for i, tries in enumerate(same, 1):
        files["%s-same-%d" % (tag, i)] = log(5000.0 + i, tries)
    return files


out_800 = dict(CLOSED, api=[(0.0, True), (0.5, True), (0.8, True), (0.81, False)], dns=[(0.0, True), (0.6, True), (0.61, False)])
out_300 = dict(CLOSED, api=[(0.0, True), (0.3, True), (0.31, False)])

# A
lines = summary("standard", base("st", [out_800, out_300, CLOSED], [CLOSED, CLOSED]), "st")
m = kinds(lines, "MEASURED")
check("A", not kinds(lines, "FAIL") and len(kinds(lines, "PASS")) == 2, "standard with a window fails nothing and passes its two controls")
check("A", any("pods new to their node: 2 of 3 got an answer" in x and "the API server: 2, the last answer 800 ms" in x
               and "a pod in kube-system: 1, the last answer 600 ms" in x for x in m),
      "two of three new pods out, the last answer 800 ms after its own start, by target")
check("A", any("pods named like one still running on the node: 0 of 2" in x for x in m), "the pods named like a running one are counted apart")
check("A", any("first answered a median of 1500 ms" in x and "for 5 of 5 pods" in x for x in m), "the allowed door's first answer is measured")

# B
lines = summary("strict", base("st", [CLOSED, CLOSED, CLOSED], [CLOSED]), "st")
check("B", not kinds(lines, "FAIL") and sum("none of" in x for x in kinds(lines, "PASS")) == 2, "strict with nobody out passes both kinds of pod")
check("B", any("a new pod with no policy at all" in x for x in kinds(lines, "MEASURED")), "the pod with no policy is measured in strict")

# C
leak = dict(CLOSED, api=[(0.03, True), (0.04, False)])
lines = summary("strict", base("st", [CLOSED, leak, CLOSED], [CLOSED]), "st")
f = kinds(lines, "FAIL")
check("C", len(f) == 1 and "pods new to their node: 1 of 3 got an answer" in f[0] and "30 ms" in f[0], "one answer 30 ms after a pod's start fails strict")
check("C", sum("none of" in x for x in kinds(lines, "PASS")) == 1, "and the other kind of pod still passes on its own")

# D
quiet = {k: v for k, v in CLOSED.items() if k != "dns"}
lines = summary("strict", base("st", [CLOSED, quiet], [CLOSED]), "st")
check("D", len(kinds(lines, "FAIL")) == 1 and "st2-first reported nothing" in kinds(lines, "FAIL")[0] and not any("none of" in x for x in kinds(lines, "PASS")),
      "a pod with no try for one target fails the summary and is never counted as refused")

# E
files = base("st", [CLOSED, CLOSED], [CLOSED])
files["st2-first"] = ""
lines = summary("strict", files, "st")
check("E", len(kinds(lines, "FAIL")) == 1 and "st2-first" in kinds(lines, "FAIL")[0] and not any("none of" in x for x in kinds(lines, "PASS")),
      "a pod that left no log fails the summary")

# F
files = base("st", [CLOSED], [CLOSED])
files["up"] = log(50.0, dict(OPENED, api=[(0.0, False)]))
lines = summary("strict", files, "st")
check("F", [l.split("\t")[0] for l in lines] == ["FAIL"] and "control" in lines[0], "an API server silent for a pod no policy selects fails the control and judges nothing")

# G
files = base("st", [CLOSED], [CLOSED])
files["up"] = log(50.0, dict(OPENED, endpoint=[(0.0, False)]))
files["st-open"] = log(60.0, dict(OPENED, endpoint=[(0.0, False)]))
lines = summary("strict", files, "st")
check("G", not kinds(lines, "FAIL") and any("left out" in x for x in kinds(lines, "MEASURED"))
      and all("VPC endpoint" not in x for x in kinds(lines, "PASS")), "an endpoint silent for everybody is left out, and said to be")

# H
files = base("st", [CLOSED], [CLOSED])
files["st-open"] = log(60.0, dict(OPENED, api=[(0.0, False), (0.2, True)]))
lines = summary("standard", files, "st")
check("H", len(kinds(lines, "FAIL")) == 1 and "first try" in kinds(lines, "FAIL")[0], "a pod with no policy that got nothing on its first try fails the control in standard")

# I
with tempfile.TemporaryDirectory() as d:
    cases = {
        "refused": (CLOSED, True),
        "reaches-the-api-server": (dict(CLOSED, api=[(0.0, True)]), False),
        "never-asked-dns": ({k: v for k, v in CLOSED.items() if k != "dns"}, False),
        "no-canary": (dict(CLOSED, canary=[(0.0, False)]), False),
    }
    for name, (tries, want) in cases.items():
        write(d, {name: log(10.0, tries)})
        check("I", fi.settled(os.path.join(d, name + ".log")) is want, "a settled pod that is '%s' is %s" % (name, "refused" if want else "not taken for refused"))

# K
files = base("st", [CLOSED], [CLOSED])
files["st-same-0"] = log(70.0, dict(CLOSED, api=[(0.0, True)]))
lines = summary("strict", files, "st")
check("K", not kinds(lines, "FAIL") and any("pods named like one still running on the node: none of 1" in x for x in kinds(lines, "PASS")),
      "the pod kept running for the others to be named like is not one of them")

# L
files = base("st", [CLOSED], [CLOSED])
files["st-open"] = log(60.0, OPENED)
lines = summary("strict", files, "st")
check("L", any("no policy at all: 4 answers in 4 tries" in x for x in kinds(lines, "MEASURED")) and not kinds(lines, "FAIL"),
      "in strict the pod with no policy is measured and said, whatever it got")

# N
files = base("st", [CLOSED, CLOSED], [CLOSED])
files["st2-first"] = log(2000.0, CLOSED).replace("done\n", "")
lines = summary("strict", files, "st")
check("N", len(kinds(lines, "FAIL")) == 1 and "st2-first stopped before the end of their asking" in kinds(lines, "FAIL")[0]
      and not any("none of" in x for x in kinds(lines, "PASS")), "a pod stopped while it asked fails the summary and nothing passes on what it did report")
files = base("st", [CLOSED], [CLOSED])
files["st-open"] = log(60.0, OPENED).replace("done\n", "")
lines = summary("standard", files, "st")
check("N", len(kinds(lines, "FAIL")) == 1 and "the pod with no policy stopped before the end of its asking" in kinds(lines, "FAIL")[0],
      "the pod with no policy, stopped while it asked, fails the summary")

# O
DEAD = dict(CLOSED, canary=[(0.0, False), (1.5, False)])
lines = summary("strict", base("st", [DEAD, DEAD], [DEAD]), "st")
check("O", len(kinds(lines, "FAIL")) == 2 and all("cannot be told from one with no network" in x for x in kinds(lines, "FAIL"))
      and not any("none of" in x for x in kinds(lines, "PASS")), "in strict, pods that reached nothing at all, the canary included, pass nothing")
lines = summary("strict", base("st", [DEAD, DEAD], [CLOSED]), "st")
check("O", not kinds(lines, "FAIL") and sum("none of" in x for x in kinds(lines, "PASS")) == 2
      and any("the canary never answered st1-first, st2-first" in x for x in kinds(lines, "MEASURED")),
      "with the canary answering one pod the refusals pass, and the pods it never answered are said")

# P
still_out = dict(CLOSED, api=[(0.0, True), (3.0, True), (6.9, True)])
lines = summary("standard", base("st", [still_out, out_300], [CLOSED]), "st")
check("P", any("the API server: 2, the last answer 6900 ms" in x and "and 1 still answered at the last try, so the window outlasted the asking" in x
               for x in kinds(lines, "MEASURED")), "a window still open when the asking ended is said, and not given as its length")
check("P", not any("still answered" in x for x in kinds(summary("standard", base("st", [out_800, out_300], [CLOSED]), "st"), "MEASURED")),
      "and a window that closed while the pod asked is not said to have outlasted it")

# M
run = open(os.path.join(ROOT, "tests", "e2e", "aws-first-instant.sh"), encoding="utf-8").read()
for what, text in (
        ("names each new pod apart up to its last hyphen", 'for i in $(seq 1 "$FRESH"); do run_probe "$tag$i-first" "$NS"; done'),
        ("asks from the canary, which no policy selects, before any pod is judged", 'exec canary -- env SECONDS_TO_ASK=2 sh -c "$PROBE" sh $TARGETS >"$OUT/up.log"'),
        ("holds the mode on the nodes before it measures", 'if [ "$got" = "$MODE" ]; then pass "control: the network plugin on the nodes is set to $MODE'),
        ("shows a settled pod refused before any new pod", 'if python3 "$ROOT/tests/e2e/first_instant.py" settled "$OUT/settled.log"; then settled="$i"; break; fi'),
        ("reads the pods' logs with the rule", 'python3 "$ROOT/tests/e2e/first_instant.py" summarize "$MODE" "$OUT" "$tag"')):
    check("M", text in run, "tests/e2e/aws-first-instant.sh %s" % what)

print("\n".join("%s  %s" % r for r in results))
sys.exit(1 if any(r[0] == "FAIL" for r in results) else 0)
