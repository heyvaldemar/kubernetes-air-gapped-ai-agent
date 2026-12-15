#!/usr/bin/env python3
"""tests/e2e/aws-first-instant.sh, started by its path and run to its end, on a cluster made up here.

Static check "firstinstant" reads the script's text and the reading of its
logs. Neither starts the script, and until AWS run 49629360411 nothing had:
it stopped there on its first line, not executable. This starts it the way
the workflow does, by its path, with a kubectl and an nc made up for it, and
holds what it says and how it ends.

The cluster made up here:

  - kubectl answers the calls the script makes and no other. A pod whose
    command is a shell script is a process here, started when the pod is
    applied, its output kept as the pod's log; exec runs in the same way.
  - nc is the network. Whether a connection is answered is decided by the
    pod that asks, the target, the mode the nodes are in and the time since
    the pod's process started: in standard a pod new to its node is answered
    by what its policy refuses for its first second and a half, in strict
    never, unless the case says the mode leaks. The spans are long beside
    the time a busy runner takes to start a process, and the cases ask
    whether any new pod was answered, not how many.
  - the clock is /proc/uptime where there is one, and a file kept to the
    hundredth of a second where there is not.

Cases:

  A  standard: it ends 0, the controls pass, and the window is measured
  B  strict: it ends 0, and no new pod is answered by what its policy refuses
  C  strict that lets a new pod out at its start: it ends 1
  D  asked for strict on nodes that are in standard: it ends 1 at the first
     control, and starts no pod
  E  strict, and one new pod the cluster did not take: it ends 1, and the
     pods that did run are not passed without it
  F  the reading of the logs stops before its end: it ends 1, where the
     checks made before the reading would have ended it 0
  G  strict with no canary left by standard: it ends 1 at once, and makes
     no canary of its own, which the mode would close

    first-instant-run.py        every case
"""
import concurrent.futures
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ME = os.path.abspath(__file__)
NS, OPEN, CANARY_NS = "first-instant", "first-instant-open", "first-instant-canary"
ADDRESS = {"api": ("10.100.0.1", "443"), "dns": ("10.42.9.9", "9153"), "endpoint": ("10.42.1.212", "443"), "canary": ("10.42.5.5", "8080")}
NODE = "ip-10-42-5-1.ec2.internal"


# ---------------------------------------------------------------- the made-up cluster

def state():
    return os.environ["FAKE_STATE"]


def scenario():
    return json.load(open(os.path.join(state(), "scenario.json")))


def pod_file(ns, name):
    return os.path.join(state(), "pods", ns, name + ".json")


def log_file(ns, name):
    return os.path.join(state(), "logs", ns, name + ".log")


def clocked(script):
    """The script, reading this cluster's clock where the machine has no /proc/uptime."""
    return script if os.path.exists("/proc/uptime") else script.replace("/proc/uptime", os.path.join(state(), "uptime"))


def fake_clock(path):
    """Seconds to the hundredth, as /proc/uptime gives them, in a file replaced whole."""
    while True:
        with open(path + ".next", "w") as f:
            f.write("%.2f 0.00\n" % time.monotonic())
        os.replace(path + ".next", path)
        time.sleep(0.004)


def fake_pod(ns, name):
    """A pod whose command is a shell script: the process, its log, and how it ended."""
    pod = json.load(open(pod_file(ns, name)))
    command = pod["command"]
    command[2] = clocked(command[2])
    env = dict(os.environ, FAKE_POD="%s/%s" % (ns, name), FAKE_POD_STARTED=repr(time.time()), SECONDS_TO_ASK=str(scenario().get("seconds", 3)))
    os.makedirs(os.path.dirname(log_file(ns, name)), exist_ok=True)
    with open(log_file(ns, name), "w") as log:
        code = subprocess.run(command, env=env, stdout=log, stderr=subprocess.DEVNULL).returncode
    if os.path.exists(pod_file(ns, name)):
        pod["phase"] = "Succeeded" if code == 0 else "Failed"
        json.dump(pod, open(pod_file(ns, name), "w"))


def fake_nc(args):
    """nc -w 1 <host> <port>: answered or not, by who asks, what, in which mode and how long after it started."""
    host, port = args[-2], args[-1]
    case = scenario()
    ns, name = os.environ["FAKE_POD"].split("/")
    since = (time.time() - float(os.environ["FAKE_POD_STARTED"])) * 1000
    target = next((t for t, a in ADDRESS.items() if a == (host, port)), None)
    new = not re.search(r"-same-[1-9]", name)  # a pod named like one still running finds its rules there
    if target is None or (target == "endpoint" and not case.get("endpoint_answers", True)):
        answer = False
    elif ns == CANARY_NS:
        answer = True
    elif ns == OPEN:
        answer = case["mode"] == "standard"
    elif target == "canary":
        answer = case["mode"] == "standard" or not new or since >= case.get("door_ms", 500)
    elif case["mode"] == "standard":
        answer = new and since < case.get("window_ms", 1500)
    else:
        answer = new and since < case.get("leak_ms", 0)
    if answer:
        sys.stdin.read()
        sys.stdout.write("HTTP/1.0 404 Not Found\r\n\r\n")
        return 0
    time.sleep(0.15)  # a dropped connection, cut short
    return 1


def fake_kubectl(args):
    with open(os.path.join(state(), "calls.log"), "a") as f:
        f.write(" ".join(a if len(a) < 60 else a[:57] + "..." for a in args) + "\n")
    ns = None
    if args[:1] == ["-n"]:
        ns, args = args[1], args[2:]
    verb, rest = args[0], args[1:]
    jsonpath = next((a for a in rest if a.startswith("jsonpath=")), "")
    if verb == "get" and rest[:2] == ["daemonset", "aws-node"]:
        sys.stdout.write(scenario()["mode"])
        return 0
    if verb == "get" and rest[0] == "namespace":
        return 0 if os.path.isdir(os.path.join(state(), "pods", rest[1])) and not sys.stdout.write("Active") else 1
    if verb == "get" and rest[0] == "node":
        sys.stdout.write(rest[1])
        return 0
    if verb == "get" and rest[:2] == ["service", "kubernetes"]:
        sys.stdout.write(ADDRESS["api"][0])
        return 0
    if verb == "get" and rest[0] == "pods" and "-l" in rest:
        sys.stdout.write(ADDRESS["dns"][0])
        return 0
    if verb == "get" and rest[0] == "pods":  # the listing a failed run leaves
        folder = os.path.join(state(), "pods", ns)
        sys.stdout.write("".join("%s\n" % f[:-5] for f in sorted(os.listdir(folder))) if os.path.isdir(folder) else "No resources found\n")
        return 0
    if verb == "get" and rest[0] == "events":
        return 0
    if verb == "get" and rest[0] == "pod":
        if not os.path.exists(pod_file(ns, rest[1])):
            sys.stderr.write('Error from server (NotFound): pods "%s" not found\n' % rest[1])
            return 1
        pod = json.load(open(pod_file(ns, rest[1])))
        sys.stdout.write(pod["node"] if "nodeName" in jsonpath else pod["ip"] if "podIP" in jsonpath else pod["phase"] if "phase" in jsonpath else "")
        return 0
    if verb == "wait":
        return 0 if os.path.exists(pod_file(ns, rest[0].split("/", 1)[1])) else 1
    if verb == "apply":
        text = sys.stdin.read()
        try:
            made = json.loads(text)
        except ValueError:
            for name in re.findall(r"kind: Namespace\nmetadata: \{name: ([a-z0-9-]+)\}", text):
                os.makedirs(os.path.join(state(), "pods", name), exist_ok=True)
            return 0
        ns, name, spec = made["metadata"]["namespace"], made["metadata"]["name"], made["spec"]
        if re.fullmatch(scenario().get("refused_pods", "$^"), name):
            sys.stderr.write('Error from server: admission webhook denied the request: pod "%s"\n' % name)
            return 1
        if not os.path.isdir(os.path.join(state(), "pods", ns)):
            sys.stderr.write('Error from server (NotFound): namespaces "%s" not found\n' % ns)
            return 1
        command = spec["containers"][0]["command"]
        pod = {"command": command, "phase": "Running", "node": NODE,
               "ip": ADDRESS["canary"][0] if name == "canary" else "10.42.5.%d" % (10 + len(os.listdir(os.path.join(state(), "pods", ns))))}
        json.dump(pod, open(pod_file(ns, name), "w"))
        if command[:2] == ["sh", "-c"]:
            subprocess.Popen([sys.executable, ME, "__pod__", ns, name], start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return 0
    if verb == "exec":
        inside = rest[rest.index("--") + 1:]
        if inside[0] == "nslookup":
            sys.stdout.write("Server:\t\t172.20.0.10\nAddress:\t172.20.0.10:53\n\nNon-authoritative answer:\nName:\t%s\nAddress: %s\n\n" % (inside[1], ADDRESS["endpoint"][0]))
            return 0
        if not os.path.exists(pod_file(ns, rest[0])):
            return 1
        inside = [clocked(a) if "/proc/uptime" in a else a for a in inside]
        env = dict(os.environ, FAKE_POD="%s/%s" % (ns, rest[0]), FAKE_POD_STARTED=repr(time.time() - 3600))
        return subprocess.run(inside, env=env).returncode
    if verb == "logs":
        if not os.path.exists(log_file(ns, rest[0])):
            return 1
        sys.stdout.write(open(log_file(ns, rest[0])).read())
        return 0
    if verb == "delete" and rest[0] == "pod":
        for path in (pod_file(ns, rest[1]),):
            if os.path.exists(path):
                os.remove(path)
        return 0
    if verb == "delete" and rest[0] == "namespace":
        for name in (a for a in rest[1:] if not a.startswith("-")):
            shutil.rmtree(os.path.join(state(), "pods", name), ignore_errors=True)
        return 0
    sys.stderr.write("the made-up kubectl was asked something the script was not known to ask: %s\n" % " ".join(args)[:200])
    return 64


# ---------------------------------------------------------------- the cases

def run(case, mode):
    """One run of the script in its own copy of what it reads; (how it ended, its checks, its measures, what it printed, the work folder)."""
    work = tempfile.mkdtemp(prefix="first-instant-run-")
    tree = os.path.join(work, "tree")
    for path in ("tests/e2e/aws-first-instant.sh", "tests/e2e/first_instant.py", "airgap/images.txt"):
        os.makedirs(os.path.dirname(os.path.join(tree, path)), exist_ok=True)
        shutil.copy2(os.path.join(ROOT, path), os.path.join(tree, path))
    fake = os.path.join(work, "state")
    os.makedirs(os.path.join(fake, "pods"))
    json.dump(case, open(os.path.join(fake, "scenario.json"), "w"))
    if mode == "strict" and case.get("canary", True):
        # What a standard run leaves for strict: the canary, running.
        os.makedirs(os.path.join(fake, "pods", CANARY_NS))
        json.dump({"command": ["httpd", "-f", "-p", "8080", "-h", "/tmp"], "phase": "Running", "node": NODE, "ip": ADDRESS["canary"][0]},
                  open(os.path.join(fake, "pods", CANARY_NS, "canary.json"), "w"))
    if case.get("reader") == "stops":
        reader = os.path.join(tree, "tests", "e2e", "first_instant.py")
        text = open(reader).read()
        head = "def summarize(mode, directory, tag):\n"
        assert text.count(head) == 1
        open(reader, "w").write(text.replace(head, head + "    raise RuntimeError('made up: the reading stops')\n"))
    tools = os.path.join(work, "bin")
    os.makedirs(tools)
    for tool in ("kubectl", "nc"):
        with open(os.path.join(tools, tool), "w") as f:
            f.write('#!/bin/sh\nexec "%s" "%s" __%s__ "$@"\n' % (sys.executable, ME, tool))
    with open(os.path.join(tools, "timeout"), "w") as f:
        f.write('#!/bin/sh\nshift\nexec "$@"\n')
    for tool in os.listdir(tools):
        os.chmod(os.path.join(tools, tool), 0o700)  # this test's own, in a folder only it reads
    env = dict(os.environ, PATH=tools + os.pathsep + os.environ["PATH"], FAKE_STATE=fake,
               REGISTRY="111122223333.dkr.ecr.us-east-1.amazonaws.com", CLUSTER="reference-platform-airgap-1", REGION="us-east-1",
               E2E_RESULTS=os.path.join(work, "e2e-results.json"), FIRST_INSTANT_DIR=os.path.join(work, "first-instant"),
               FIRST_INSTANT_PODS="2", FIRST_INSTANT_SAME="1")
    clock = None
    if not os.path.exists("/proc/uptime"):
        clock = subprocess.Popen([sys.executable, ME, "__clock__", os.path.join(fake, "uptime")])
        time.sleep(0.2)
    try:
        # By its path, as the workflow starts it: a file that is not executable ends here.
        r = subprocess.run([os.path.join(tree, "tests", "e2e", "aws-first-instant.sh"), mode], env=env, cwd=tree,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=240)
        code, said = r.returncode, r.stdout
    except (OSError, subprocess.TimeoutExpired) as e:
        code, said = None, "could not be run to its end: %s" % e
    finally:
        if clock:
            clock.send_signal(signal.SIGTERM)
    results = {"checks": [], "measured": []}
    if os.path.exists(env["E2E_RESULTS"]):
        results = json.load(open(env["E2E_RESULTS"]))
    return code, results["checks"], results.get("measured", []), said, work


def held(letter, what, case, mode, want):
    """Run one case and hold it to `want`, a function of the run that gives the things that are wrong."""
    code, checks, measured, said, work = run(case, mode)
    try:
        wrong = want(code, checks, measured, work)
    except Exception as e:  # a missing file or key is the case failing, not this test
        wrong = ["%s: %s" % (type(e).__name__, e)]
    shutil.rmtree(work, ignore_errors=True)
    lines = ["%s  %s  %s%s" % ("FAIL" if wrong else "PASS", letter, what, ": " + "; ".join(wrong) if wrong else "")]
    if wrong:
        lines += ["      | " + line for line in said.splitlines()[-25:]]
    return bool(wrong), lines


def passed(checks, text):
    return any(c["passed"] and text in c["name"] for c in checks)


def failed(checks, text):
    return any(not c["passed"] and text in c["name"] for c in checks)


def standard(code, checks, measured, work):
    kept = json.load(open(os.path.join(work, "first-instant", "standard.json")))
    return [w for w, bad in (
        ("it ended %s, not 0" % code, code != 0),
        ("a check failed: %s" % [c["name"] for c in checks if not c["passed"]], any(not c["passed"] for c in checks)),
        ("no control that the nodes are in standard", not passed(checks, "the network plugin on the nodes is set to standard")),
        ("no settled pod shown refused first", not passed(checks, "a settled pod behind the policies reaches the canary and nothing else")),
        ("no control that a pod no policy selects is answered", not passed(checks, "from a pod no policy selects, the API server and a pod in kube-system and a VPC endpoint and the canary answer")),
        ("no control of a new pod with no policy", not passed(checks, "a new pod with no policy gets an answer on its first try")),
        ("the window of the pods new to their node not measured: %s" % measured,
         not any(re.search(r"standard mode, pods new to their node: [12] of 2 got an answer from what their policy refuses \(the API server: ", m) for m in measured)),
        ("the pod named like one still running not measured as refused from the start: %s" % measured,
         not any("standard mode, pods named like one still running on the node: 0 of 1 got an answer" in m for m in measured)),
        ("the logs not kept as JSON: %s" % sorted(kept["logs"]), not {"up", "targets", "std-open", "std1-first", "std2-first", "std-same-0", "std-same-1"} <= set(kept["logs"])),
        ("the canary deleted in standard, so strict would have to make one", not os.path.exists(os.path.join(work, "state", "pods", CANARY_NS, "canary.json"))),
        ("the namespaces of the pods left behind", os.path.isdir(os.path.join(work, "state", "pods", NS)) or os.path.isdir(os.path.join(work, "state", "pods", OPEN))),
    ) if bad]


def strict(code, checks, measured, work):
    return [w for w, bad in (
        ("it ended %s, not 0" % code, code != 0),
        ("a check failed: %s" % [c["name"] for c in checks if not c["passed"]], any(not c["passed"] for c in checks)),
        ("no control that the nodes are in strict", not passed(checks, "the network plugin on the nodes is set to strict")),
        ("new pods not held", not passed(checks, "strict mode, pods new to their node: none of 2 got an answer")),
        ("pods named like one running not held", not passed(checks, "strict mode, pods named like one still running on the node: none of 1 got an answer")),
        ("the pod with no policy not measured as closed: %s" % measured, not any("strict mode, a new pod with no policy at all: 0 answers in" in m for m in measured)),
        ("the door's opening not measured: %s" % measured, not any("strict mode: the canary, the one door the policies allow, first answered a median of" in m for m in measured)),
        ("the canary left behind after strict", os.path.isdir(os.path.join(work, "state", "pods", CANARY_NS))),
        ("strict.json not kept", not os.path.exists(os.path.join(work, "first-instant", "strict.json"))),
    ) if bad]


def leaks(code, checks, measured, work):
    return [w for w, bad in (
        ("it ended %s, not 1" % code, code != 1),
        ("the pods that got out not failed: %s" % [c["name"] for c in checks],
         not any(not c["passed"] and re.search(r"strict mode, pods new to their node: [12] of 2 got an answer from what their policy refuses", c["name"]) for c in checks)),
    ) if bad]


def not_made(code, checks, measured, work):
    return [w for w, bad in (
        ("it ended %s, not 1" % code, code != 1),
        ("the pod the cluster did not take not failed on: %s" % [c["name"] for c in checks],
         not any(not c["passed"] and "str2-first reported nothing for a target they were to ask" in c["name"] for c in checks)),
        ("pods held all the same: %s" % [c["name"] for c in checks], passed(checks, "strict mode, pods new to their node")),
    ) if bad]


def reader_stops(code, checks, measured, work):
    return [w for w, bad in (
        ("it ended %s, not 1" % code, code != 1),
        ("the reading that stopped not failed on: %s" % [c["name"] for c in checks], not failed(checks, "the reading of the pods' logs stopped before its end")),
    ) if bad]


def no_canary(code, checks, measured, work):
    calls = open(os.path.join(work, "state", "calls.log")).read()
    return [w for w, bad in (
        ("it ended %s, not 1" % code, code != 1),
        ("the missing canary not failed on: %s" % [c["name"] for c in checks], not failed(checks, "the canary that standard makes is not there")),
        ("a canary made in strict all the same, or a pod started",
         calls.count("apply -f -") != 1 or os.path.exists(os.path.join(work, "state", "pods", CANARY_NS, "canary.json"))),
    ) if bad]


def wrong_mode(code, checks, measured, work):
    calls = open(os.path.join(work, "state", "calls.log")).read()
    return [w for w, bad in (
        ("it ended %s, not 1" % code, code != 1),
        ("the mode's control not failed: %s" % [c["name"] for c in checks], not failed(checks, "the network plugin on the nodes is set to 'standard', not strict")),
        ("pods started all the same", "apply" in calls),
        ("more said than the one control: %s" % [c["name"] for c in checks], len(checks) != 1),
    ) if bad]


CASES = [
    ("A", "standard: ends 0, the controls pass, the window is measured and the canary is left for strict", {"mode": "standard"}, "standard", standard),
    ("B", "strict: ends 0, and no new pod is answered by what its policy refuses", {"mode": "strict", "window_ms": 0}, "strict", strict),
    ("C", "strict that lets a new pod out at its start: ends 1", {"mode": "strict", "leak_ms": 1500}, "strict", leaks),
    ("D", "asked for strict on nodes in standard: ends 1 at the first control and starts no pod", {"mode": "standard"}, "strict", wrong_mode),
    ("E", "strict, and one new pod the cluster did not take: ends 1, and the others are not passed without it", {"mode": "strict", "refused_pods": "str2-first"}, "strict", not_made),
    ("F", "the reading of the logs stops: ends 1, where the checks made before it would have ended it 0", {"mode": "strict", "reader": "stops"}, "strict", reader_stops),
    ("G", "strict with no canary left by standard: ends 1 at once, and makes no canary that the mode would close", {"mode": "strict", "canary": False}, "strict", no_canary),
]


def main(argv):
    if argv[1:2] == ["__kubectl__"]:
        return fake_kubectl(argv[2:])
    if argv[1:2] == ["__nc__"]:
        return fake_nc(argv[2:])
    if argv[1:2] == ["__pod__"]:
        fake_pod(argv[2], argv[3])
        return 0
    if argv[1:2] == ["__clock__"]:
        fake_clock(argv[2])
        return 0
    script = os.path.join(ROOT, "tests", "e2e", "aws-first-instant.sh")
    lines, bad = [], 0
    if os.stat(script).st_mode & stat.S_IXUSR:
        lines.append("PASS  X  tests/e2e/aws-first-instant.sh is executable, as the workflow starts it")
    else:
        lines.append("FAIL  X  tests/e2e/aws-first-instant.sh is not executable (mode %o): the workflow starts it by its path" % stat.S_IMODE(os.stat(script).st_mode))
        bad += 1
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(CASES)) as pool:
        for wrong, said in pool.map(lambda c: held(*c), CASES):
            bad += wrong
            lines += said
    print("\n".join(lines))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
