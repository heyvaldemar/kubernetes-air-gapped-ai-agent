#!/usr/bin/env python3
"""What the pods of tests/e2e/aws-first-instant.sh saw in their first instant (ADR 26, "On EKS").

    first_instant.py settled <log>
        exit 0 when the pod reached the canary and neither the API server
        nor CoreDNS: the policy has been handled
    first_instant.py summarize <standard|strict> <dir> <tag>
        one line for each thing seen, "<PASS|FAIL|MEASURED><TAB><text>"
    first_instant.py keep <standard|strict> <dir> <file.json>
        every log under <dir> as one JSON file, for the run's artifact

A pod's log is what its loops printed: "start <uptime>", then one line a
try, "<target> <uptime> <answered|nothing>", the uptime read before the try
was made, in seconds to the hundredth. Every time below is counted from the
pod's own "start", in milliseconds.

The targets a policy refuses are api (the API server), dns (CoreDNS's
metrics port) and endpoint (a VPC endpoint by address); canary is the one it
allows. A refused target is judged only when up.log, asked from the canary
pod, which no policy selects, shows that it answers at all: a target that is
silent for everybody says nothing of a policy.

A pod that reported nothing for a target is never counted as refused. Its
silence is no measure, and the summary fails on it. So does a log with no
last line "done": a pod that was stopped while it asked reported less than
it would have. In strict, pods that got no answer from what their policy
refuses pass only if the canary answered at least one of them: a pod that is
refused cannot otherwise be told from one with no network at all.

A window in standard can outlast the seconds a pod asks. A pod whose last try
at a refused target was still answered is counted, and said.

Run on logs made up for it by static check "firstinstant"
(tests/static/first-instant.py).
"""
import json
import os
import statistics
import sys

REFUSED = ("api", "dns", "endpoint")
ALLOWED = "canary"
NAMES = {"api": "the API server", "dns": "a pod in kube-system", "endpoint": "a VPC endpoint", "canary": "the canary"}


def parse(path):
    """A pod's log: its start, and each target's tries as (ms since start, answered)."""
    start, tries = None, {}
    try:
        lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    except OSError:
        return None, {}
    for line in lines:
        f = line.split()
        try:
            if len(f) == 2 and f[0] == "start":
                start = float(f[1])
            elif len(f) == 3 and f[2] in ("answered", "nothing") and start is not None:
                tries.setdefault(f[0], []).append((round((float(f[1]) - start) * 1000), f[2] == "answered"))
        except ValueError:
            continue
    return start, tries


def answered(tries, target):
    return [t for t, ok in tries.get(target, []) if ok]


def finished(path):
    """Whether the pod's loops ran to their end: they print "done" when they have."""
    try:
        return "done" in open(path, encoding="utf-8", errors="replace").read().split()
    except OSError:
        return False


def settled(path):
    _, tries = parse(path)
    reached = bool(answered(tries, ALLOWED))
    asked = all(tries.get(t) for t in ("api", "dns"))
    refused = not any(answered(tries, t) for t in REFUSED)
    return reached and asked and refused


def usable(directory):
    """The refused targets that answer a pod no policy selects."""
    _, tries = parse(os.path.join(directory, "up.log"))
    return [t for t in REFUSED if answered(tries, t)], bool(answered(tries, ALLOWED))


def pods(directory, names):
    """Each named pod's tries, and the pods that cannot be read."""
    seen, unread = {}, []
    for name in names:
        start, tries = parse(os.path.join(directory, name + ".log"))
        if start is None:
            unread.append(name)
        else:
            seen[name] = tries
    return seen, unread


def named(directory, tag, kind):
    """The pods of one kind that left a log: first for new to the node, same for named like one running."""
    out = []
    for f in sorted(os.listdir(directory)):
        if not f.endswith(".log"):
            continue
        name = f[:-4]
        if kind == "first" and name.startswith(tag) and name.endswith("-first") and name[len(tag):-6].isdigit():
            out.append(name)
        if kind == "same" and name.startswith(tag + "-same-") and name[len(tag) + 6:].isdigit() and name != tag + "-same-0":
            out.append(name)
    return out


def out_of(seen, targets):
    """Which pods got an answer from a refused target, how late the last one came, and how many were still answered at their last try."""
    got, last, still = {t: [] for t in targets}, {t: 0 for t in targets}, {t: 0 for t in targets}
    for name, tries in seen.items():
        for t in targets:
            a = answered(tries, t)
            if a:
                got[t].append(name)
                last[t] = max(last[t], a[-1])
                still[t] += tries[t][-1][1]
    anyone = sorted({n for t in targets for n in got[t]})
    return anyone, got, last, still


def silent(seen, targets):
    """Pods with no try at all for a target they were to ask."""
    return sorted(n for n, tries in seen.items() if any(not tries.get(t) for t in targets))


def by_target(got, last, still, targets):
    return "; ".join("%s: %d, the last answer %d ms after the pod's process started%s"
                     % (NAMES[t], len(got[t]), last[t],
                        ", and %d still answered at the last try, so the window outlasted the asking" % still[t] if still[t] else "")
                     for t in targets if got[t])


def doors(seen):
    """When the canary first answered each pod, and the pods it never answered."""
    first = [answered(tries, ALLOWED)[0] for tries in seen.values() if answered(tries, ALLOWED)]
    never = sorted(n for n, tries in seen.items() if not answered(tries, ALLOWED))
    return first, never


def summarize(mode, directory, tag):
    lines = []
    say = lambda kind, text: lines.append("%s\t%s" % (kind, text))
    targets, canary_up = usable(directory)
    judged = " and ".join(NAMES[t] for t in targets)
    if not canary_up or not {"api", "dns"} <= set(targets):
        say("FAIL", "control: from a pod no policy selects, the API server, CoreDNS and the canary did not all answer, so no silence below is a policy's")
        return lines
    say("PASS", "control: from a pod no policy selects, %s and the canary answer" % judged)
    if "endpoint" not in targets:
        say("MEASURED", "%s mode: the VPC endpoint gave no answer to a plain request even with no policy, and is left out" % mode)

    sets = {}
    for kind in ("first", "same"):
        names = named(directory, tag, kind)
        seen, unread = pods(directory, names)
        bad = sorted(set(unread) | set(silent(seen, targets + [ALLOWED])))
        if bad or not names:
            say("FAIL", "%s mode: %s reported nothing for a target they were to ask, so their silence is no measure"
                % (mode, ", ".join(bad) if bad else "no pod of kind '%s' left a log, and so" % kind))
            return lines
        cut = sorted(n for n in seen if not finished(os.path.join(directory, n + ".log")))
        if cut:
            say("FAIL", "%s mode: %s stopped before the end of their asking, so what they did not report is no measure" % (mode, ", ".join(cut)))
            return lines
        sets[kind] = seen
    words = {"first": "pods new to their node", "same": "pods named like one still running on the node"}

    open_start, open_tries = parse(os.path.join(directory, tag + "-open.log"))
    if open_start is None or silent({"open": open_tries}, targets + [ALLOWED]):
        say("FAIL", "%s mode: the pod with no policy reported nothing for a target it was to ask" % mode)
        return lines
    if not finished(os.path.join(directory, tag + "-open.log")):
        say("FAIL", "%s mode: the pod with no policy stopped before the end of its asking" % mode)
        return lines

    if mode == "standard":
        late = [t for t in targets + [ALLOWED] if not open_tries[t][0][1]]
        if late:
            say("FAIL", "control: a new pod with no policy got no answer on its first try from %s, so a silence at a pod's first instant is not known to be a policy's"
                % ", ".join(NAMES[t] for t in late))
        else:
            say("PASS", "control: a new pod with no policy gets an answer on its first try from %s and the canary" % judged)
        for kind in ("first", "same"):
            anyone, got, last, still = out_of(sets[kind], targets)
            if anyone:
                say("MEASURED", "standard mode, %s: %d of %d got an answer from what their policy refuses (%s)"
                    % (words[kind], len(anyone), len(sets[kind]), by_target(got, last, still, targets)))
            else:
                say("MEASURED", "standard mode, %s: 0 of %d got an answer from what their policy refuses, %s"
                    % (words[kind], len(sets[kind]), judged))
    else:
        door = any(answered(t, ALLOWED) for kind in sets for t in sets[kind].values())
        for kind in ("first", "same"):
            anyone, got, last, still = out_of(sets[kind], targets)
            tries = sum(len(t[x]) for t in sets[kind].values() for x in targets)
            if anyone:
                say("FAIL", "strict mode, %s: %d of %d got an answer from what their policy refuses (%s)"
                    % (words[kind], len(anyone), len(sets[kind]), by_target(got, last, still, targets)))
            elif not door:
                say("FAIL", "strict mode, %s: none of %d got an answer from %s, and the canary answered no pod either, so a pod that is refused cannot be told from one with no network"
                    % (words[kind], len(sets[kind]), judged))
            else:
                say("PASS", "strict mode, %s: none of %d got an answer from %s, in %d tries from their first instant"
                    % (words[kind], len(sets[kind]), judged, tries))
        answers = sum(len(answered(open_tries, t)) for t in targets + [ALLOWED])
        asked = sum(len(open_tries[t]) for t in targets + [ALLOWED])
        say("MEASURED", "strict mode, a new pod with no policy at all: %d answers in %d tries from %s and the canary, which every pod off the host network would start with"
            % (answers, asked, judged))

    first, never = doors({n: t for kind in sets for n, t in sets[kind].items()})
    if first:
        say("MEASURED", "%s mode: the canary, the one door the policies allow, first answered a median of %d ms after a pod's process started, %d ms at the latest, for %d of %d pods"
            % (mode, round(statistics.median(first)), max(first), len(first), len(first) + len(never)))
    if never:
        say("MEASURED", "%s mode: the canary never answered %s in the seconds they asked" % (mode, ", ".join(never)))
    return lines


def keep(mode, directory, path):
    """Everything the pods printed, as they printed it, in one JSON file."""
    logs = {}
    for f in sorted(os.listdir(directory)):
        if f.endswith((".log", ".txt")):
            logs[f.rsplit(".", 1)[0]] = open(os.path.join(directory, f), encoding="utf-8", errors="replace").read().splitlines()
    with open(path, "w", encoding="utf-8") as out:
        json.dump({"mode": mode, "clock": "seconds of the node's uptime, read before each try", "logs": logs}, out, indent=1)


def main(argv):
    if len(argv) == 3 and argv[1] == "settled":
        return 0 if settled(argv[2]) else 1
    if len(argv) == 5 and argv[1] == "keep" and argv[2] in ("standard", "strict"):
        keep(argv[2], argv[3], argv[4])
        return 0
    if len(argv) == 5 and argv[1] == "summarize" and argv[2] in ("standard", "strict"):
        print("\n".join(summarize(argv[2], argv[3], argv[4])))
        return 0
    print(__doc__.strip().splitlines()[0], file=sys.stderr)
    print("usage: first_instant.py settled <log> | summarize <standard|strict> <dir> <tag> | keep <standard|strict> <dir> <file.json>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
