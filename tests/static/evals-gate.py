#!/usr/bin/env python3
"""scripts/evals.sh, run whole on a made-up cluster: its gate, and whose log it reads.

The evals Job starts behind an init container, wait-for-the-wall (ADR 26). When
the network policy never takes hold the gate ends 1 after 60 seconds and the
agent's container never starts, so the agent's own log holds nothing. That way
through scripts/evals.sh is taken only by a run that has already gone wrong,
on a cluster that is paid for by the minute. It is taken here first, on a
cluster made up for it: a kubectl that says the Job failed and how its gate
ended.

    tests/static/evals-gate.py

It shows what a failed run prints: the gate named as the cause, in the gate's
own words, when the gate ended 1; and no blame on the gate when it ended 0 or
its end could not be read; and, when it ended 0, the seconds the agent waited
behind it, which every run says and keeps. And it shows whose log the verdict
is read from: with the MCP server and the records service restarted just
before and their old pods still stopping, the new pods'. It shows nothing
about a cluster.
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

KUBECTL = r"""#!/usr/bin/env bash
# A cluster made up for tests/static/evals-gate.py: the evals Job has failed.
case " $* " in
  *" create token "*) printf 'token\n' ;;
  *" apply "*) cat >/dev/null ;;
  *" get svc "*) printf 'gw' ;;
  *" get job evals "*) printf '1' ;;
  *" logs job/evals -c agent "*) cat "$KUBE_FAKE/agent.log" ;;
  *" logs job/evals -c wait-for-the-wall "*) cat "$KUBE_FAKE/gate.log" ;;
  *" get pods -l job-name=evals -o jsonpath="*) cat "$KUBE_FAKE/gate.state" ;;
  *" get pods -l job-name=evals "*) printf 'NAME READY STATUS\nevals-abcde 0/1 %s\n' "$(cat "$KUBE_FAKE/phase")" ;;
  # Restarted a moment ago: the old pod is still stopping, and it is the one
  # `logs deploy/...` picks here, as it did on a real cluster on 2026-12-26.
  *" -n corp get pod "*" --sort-by=.metadata.creationTimestamp "*) printf 'pod/records-api-old\npod/records-api-new\n' ;;
  *" -n mcp get pod "*" --sort-by=.metadata.creationTimestamp "*) printf 'pod/mcp-server-old\npod/mcp-server-new\n' ;;
  *" -n corp logs pod/records-api-new "*) printf '{"records": ["C1001"]}\n' ;;
  *" -n mcp logs pod/mcp-server-new "*) printf '{"pod": "new"}\n' ;;
  *" -n corp logs "*) printf '{"records": ["C9999"]}\n' ;;
  *" -n mcp logs "*) printf '{"pod": "old"}\n' ;;
  *) : ;;
esac
"""

WAITING = 'Error from server (BadRequest): container "agent" in pod "evals-abcde" is waiting to start: PodInitializing\n'


def run(state, said, agent_log, phase):
    """Run the script once against the made-up cluster; its exit code, what it printed and the logs it kept."""
    with tempfile.TemporaryDirectory(prefix="evals-gate-") as work:
        fake = os.path.join(work, "fake")
        os.makedirs(os.path.join(fake, "bin"))
        kubectl = os.path.join(fake, "bin", "kubectl")
        with open(kubectl, "w", encoding="utf-8") as f:
            f.write(KUBECTL)
        os.chmod(kubectl, 0o700)
        for name, content in (("gate.state", state), ("gate.log", said), ("agent.log", agent_log), ("phase", phase)):
            with open(os.path.join(fake, name), "w", encoding="utf-8") as f:
                f.write(content)
        env = dict(os.environ, PATH=os.path.join(fake, "bin") + os.pathsep + os.environ["PATH"], KUBE_FAKE=fake,
                   INSIDE="registry.example.test/run-1", GATE_API_SERVER="on", MODEL="made-up",
                   EVALS_OUT=os.path.join(work, "out"))
        for name in ("E2E_RESULTS", "EVALS_RESULTS", "ATTEMPTS", "EVALS_DEADLINE_SECONDS"):
            env.pop(name, None)
        r = subprocess.run([os.path.join(ROOT, "scripts", "evals.sh")], cwd=ROOT, env=env,
                           capture_output=True, text=True, timeout=120)
        kept = {}
        for name in ("mcp-audit.jsonl", "records-state.json"):
            path = os.path.join(work, "out", name)
            kept[name] = open(path, encoding="utf-8").read() if os.path.exists(path) else "no file"
        return r.returncode, r.stdout, kept


failures = []


def case(name, problems):
    if problems:
        failures.append(name)
        print("FAIL  %s: %s" % (name, "; ".join(problems)))
    else:
        print("PASS  %s" % name)


BLAME = "  FAIL  the agent did not start: its gate, wait-for-the-wall, ended "
NOTHING = "  FAIL  the agent produced no results"

# A. The network policy never took hold: the gate ended 1, the agent never started.
code, out, _ = run("1 2026-12-20T03:00:00Z 2026-12-20T03:01:00Z", "the network policy never took hold\n", WAITING, "Init:Error")
problems = []
if code != 1:
    problems.append("it ended %d" % code)
want = BLAME + "1 with the API server's half on, and said: the network policy never took hold"
if want not in out:
    problems.append("the gate is not named as the cause in its own words: %s" % [l for l in out.splitlines() if "FAIL" in l])
elif NOTHING not in out or out.index(want) > out.index(NOTHING):
    problems.append("the gate's line does not come before the line on the agent's empty log")
if "evals-abcde" not in out or "Init:Error" not in out:
    problems.append("the Job's pod and its state are not shown")
case("A. the gate ended 1: the run says the agent did not start and why, in the gate's words, and ends 1", problems)

# B. The gate let the agent through, 63 seconds across a minute's end, and the
# agent said nothing: not the gate's doing, and the wait is said in seconds.
code, out, kept = run("0 2026-12-20T02:59:58Z 2026-12-20T03:01:01Z", "", "", "Error")
problems = []
if code != 1:
    problems.append("it ended %d" % code)
if BLAME in out or "could not be read" in out:
    problems.append("the gate is blamed, or called unread, though it ended 0")
if NOTHING not in out:
    problems.append("the agent's empty log is not what the run names")
want = "  ..    the agent started behind its gate, the API server's half on: wait-for-the-wall ended 0 after 63 s\n"
if want not in out:
    problems.append("the seconds the agent waited behind its gate are not said: %s" % [l for l in out.splitlines() if "gate" in l])
case("B. the gate ended 0 after 63 s and the agent produced nothing: the wait is said, the gate not blamed, the run ends 1", problems)

# C. The Job's pod is gone, or its gate has not ended: said, and not called a failure of the gate.
code, out, _ = run("", "", WAITING, "Init:0/1")
problems = []
if code != 1:
    problems.append("it ended %d" % code)
if BLAME in out:
    problems.append("the gate is blamed though nothing says how it ended")
if "how the gate, wait-for-the-wall, ended could not be read" not in out:
    problems.append("the run does not say that the gate's end could not be read")
case("C. the gate's end cannot be read: said so, the gate not blamed, and the run ends 1", problems)

# D. In the run of B both services had been restarted a moment before, and
# their old pods were still stopping: what is kept is the new pods' word.
problems = []
if kept["mcp-audit.jsonl"] != '{"pod": "new"}\n':
    problems.append("the MCP server's audit is not the newest pod's: %r" % kept["mcp-audit.jsonl"])
if '"C1001"' not in kept["records-state.json"]:
    problems.append("the records service's state is not the newest pod's: %r" % kept["records-state.json"])
case("D. the old pods still stopping: the audit and the records are read from the newest pods", problems)

sys.exit(1 if failures else 0)
