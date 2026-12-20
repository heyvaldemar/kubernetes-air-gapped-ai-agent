#!/usr/bin/env python3
"""tests/e2e/run.sh with CHECKS=gate, started by its path and run to its end.

In a cloud run the gate's check is step 13 of the e2e by itself, a step of its
own, late (ADR 26, "On EKS"). That way through the script is taken nowhere but
on a paid run: kind's e2e takes CHECKS=all. Run 49629360411 stopped at a script
no check had ever started, so this one is started here, against a cluster made
up for it: a kubectl that hands back a Job, takes the pods it is given, and
says for each pod what the test wrote down as its log.

    tests/static/gate-run.py

It shows the script's own way through: that 9, 10 and 11 are left alone, that
the pod without the gate is made first and is a control, what ends 0 and what
ends 1, and that the checks are added to what the run's earlier steps wrote.
It shows nothing about EKS.
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INSIDE = "registry.example.test/run-1"

KUBECTL = r"""#!/usr/bin/env bash
# A cluster made up for tests/static/gate-run.py.
printf '%s\n' "$*" >>"$KUBE_FAKE/calls"
name=""
for a in "$@"; do case "$a" in e2e-*|pod/e2e-*) name="${a#pod/}" ;; esac; done
case " $* " in
  *" get pods -l k8s-app=kube-dns "*) [ -e "$KUBE_FAKE/no-dns" ] || printf '10.0.0.9' ;;
  *" create --dry-run=client -o json -f - "*) cat >/dev/null; cat "$KUBE_FAKE/job.json" ;;
  *" apply -f - "*) cat >>"$KUBE_FAKE/applied"; printf '\n' >>"$KUBE_FAKE/applied" ;;
  *" logs "*) cat "$KUBE_FAKE/logs-$name" 2>/dev/null ;;
  *" get pod "*) printf 'Succeeded' ;;
  *) : ;;
esac
"""

JOB = {"apiVersion": "batch/v1", "kind": "Job", "metadata": {"name": "evals", "namespace": "agents"},
       "spec": {"template": {
           "metadata": {"labels": {"app.kubernetes.io/name": "evals"}},
           "spec": {"restartPolicy": "Never", "serviceAccountName": "support-agent",
                    "initContainers": [{"name": "wait-for-the-wall", "image": INSIDE + "/docker.io/library/python:3"}],
                    "containers": [{"name": "agent", "image": INSIDE + "/docker.io/library/python:3", "args": ["x"],
                                    "volumeMounts": [{"name": "t", "mountPath": "/t"}],
                                    "resources": {"limits": {"cpu": "250m", "memory": "128Mi"}}}],
                    "volumes": [{"name": "t", "emptyDir": {}}]}}}}

OPEN = ["api-server answered", "api-server answered", "kube-system answered", "internet nothing",
        "mcp-server answered", "api-server nothing", "kube-system nothing"]
SHUT = ["mcp-server answered", "api-server nothing", "kube-system nothing", "internet nothing",
        "api-server nothing", "kube-system nothing", "internet nothing"]
EARLIER = {"checks": [{"name": "a check an earlier step wrote", "passed": True}],
           "measured": ["a measure an earlier step wrote"]}


def run(ungated, gated, dns=True, mode="gate"):
    """Run the script once; its exit code, what it printed, the results file and the pods it made."""
    with tempfile.TemporaryDirectory(prefix="gate-run-") as work:
        fake = os.path.join(work, "fake")
        os.makedirs(os.path.join(fake, "bin"))
        kubectl = os.path.join(fake, "bin", "kubectl")
        with open(kubectl, "w", encoding="utf-8") as f:
            f.write(KUBECTL)
        os.chmod(kubectl, 0o700)
        with open(os.path.join(fake, "job.json"), "w", encoding="utf-8") as f:
            json.dump(JOB, f)
        for name, lines in (("e2e-nogate-instant", ungated), ("e2e-first-instant", gated)):
            with open(os.path.join(fake, "logs-" + name), "w", encoding="utf-8") as f:
                f.write("".join(line + "\n" for line in lines))
        if not dns:
            open(os.path.join(fake, "no-dns"), "w", encoding="utf-8").close()
        results = os.path.join(work, "results.json")
        with open(results, "w", encoding="utf-8") as f:
            json.dump(EARLIER, f)
        env = dict(os.environ, PATH=os.path.join(fake, "bin") + os.pathsep + os.environ["PATH"],
                   KUBE_FAKE=fake, INSIDE=INSIDE, CHECKS=mode, E2E_RESULTS=results)
        env.pop("GATE_API_SERVER", None)
        r = subprocess.run([os.path.join(ROOT, "tests", "e2e", "run.sh")], cwd=ROOT, env=env,
                           capture_output=True, text=True, timeout=120)
        with open(results, encoding="utf-8") as f:
            written = json.load(f)
        applied = []
        path = os.path.join(fake, "applied")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                applied = [json.loads(line) for line in f if line.strip()]
        return r.returncode, r.stdout + r.stderr, written, applied


def failed_checks(written):
    return [c["name"] for c in written["checks"] if not c["passed"]]


failures = []


def case(name, problems):
    if problems:
        failures.append(name)
        print("FAIL  %s: %s" % (name, "; ".join(problems)))
    else:
        print("PASS  %s" % name)


# A. All is well: the pod without the gate was answered, the pod behind it was not.
code, out, written, applied = run(OPEN, SHUT)
problems = []
if code != 0:
    problems.append("it ended %d: %s" % (code, out.strip().splitlines()[-3:]))
if "== 13. a pod asking from its first instant" not in out:
    problems.append("step 13 did not run")
if any(("== %s. " % n) in out for n in ("9", "10", "11", "12")):
    problems.append("a step other than 13 ran")
if written["checks"][:1] != EARLIER["checks"] or written["measured"][:1] != EARLIER["measured"]:
    problems.append("what an earlier step wrote is gone from the results")
new = written["checks"][1:]
if len(new) != 3 or not all(c["passed"] for c in new):
    problems.append("not three checks passed and added: %s" % [(c["name"][:40], c["passed"]) for c in new])
if not any(c["name"].startswith("control: without the gate, the same pod got an answer from the API server") for c in new):
    problems.append("the pod without the gate is not a control")
if not any("without the gate, a pod made from the agents' Job got 2 answers from the API server and 1 from a pod in kube-system, in 5 tries" in m
           for m in written["measured"]):
    problems.append("what the pod without the gate got is not measured: %s" % written["measured"][1:])
if [p["metadata"]["name"] for p in applied] != ["e2e-nogate-instant", "e2e-first-instant"]:
    problems.append("the pod without the gate is not made first, then the pod behind it: %s" % [p["metadata"]["name"] for p in applied])
else:
    bare, gated = applied
    if "initContainers" in bare["spec"] or [c["name"] for c in gated["spec"].get("initContainers", [])] != ["wait-for-the-wall"]:
        problems.append("the first pod keeps the gate, or the second lost it")
    for pod in applied:
        agent = pod["spec"]["containers"][0]
        if not agent["image"].startswith(INSIDE + "/") or "busybox" not in agent["image"]:
            problems.append("%s does not run busybox from the registry inside: %s" % (pod["metadata"]["name"], agent["image"]))
        if agent["resources"]["limits"].get("memory") != "256Mi" or "volumeMounts" in agent or "volumes" in pod["spec"]:
            problems.append("%s keeps the Job's volumes or its memory limit" % pod["metadata"]["name"])
        if agent["command"][-1] != "10.0.0.9":
            problems.append("%s is not given the CoreDNS pod's own address" % pod["metadata"]["name"])
case("A. the pod without the gate answered, the pod behind it not: ends 0, three checks added to the run's", problems)

# B. The gate does not hold: the pod behind it got an answer.
code, out, written, _ = run(OPEN, SHUT + ["api-server answered"])
problems = []
if code != 1:
    problems.append("it ended %d" % code)
if not any(n.startswith("a pod made from the agents' Job got an answer at its first instant") for n in failed_checks(written)):
    problems.append("no failed check says the pod got an answer: %s" % failed_checks(written))
case("B. the pod behind the gate got an answer from the API server: ends 1", problems)

# C. The question reached nobody: without the gate, no answer from the API server either.
code, out, written, _ = run(["api-server nothing", "kube-system nothing", "internet nothing", "mcp-server answered"], SHUT)
problems = []
if code != 1:
    problems.append("it ended %d" % code)
if not any(n.startswith("control: without the gate, the same pod got no answer from the API server either") for n in failed_checks(written)):
    problems.append("no failed control says so: %s" % failed_checks(written))
case("C. without the gate the API server answered nobody: the silence proves nothing, ends 1", problems)

# D. The pod behind the gate said nothing at all.
code, out, written, _ = run(OPEN, [])
problems = []
if code != 1:
    problems.append("it ended %d" % code)
if len(failed_checks(written)) < 2:
    problems.append("not both the door's control and the silence failed: %s" % failed_checks(written))
case("D. the pod behind the gate reported nothing: ends 1", problems)

# E. No address of a pod in kube-system to ask.
code, out, written, _ = run(OPEN, SHUT, dns=False)
problems = []
if code != 1:
    problems.append("it ended %d" % code)
if not any(n.startswith("control: no address of a pod in kube-system") for n in failed_checks(written)):
    problems.append("no failed control says so: %s" % failed_checks(written))
case("E. no CoreDNS pod's address: a failed control, ends 1", problems)

sys.exit(1 if failures else 0)
