#!/usr/bin/env python3
"""What tests/e2e/gateway.sh says when a request gets no HTTP answer at all.

In run 50278706300 the first request through the gateway failed at once and the
check said only "HTTP 0, answered by 'URLError'": the kind of error, not its
cause, so a refused connection could not be told from a name that did not
resolve. The client now says the cause too. That line is written only when a
request fails, on a cluster, so it is asked for here first: the client's own
code, taken out of the script as it stands, is run against a port on this
machine where nothing listens.

    tests/static/gateway-ask.py

It shows that a failed request names its cause and errno, in one line that
still starts with 0 and the kind of error, and that the request is made once.
"""
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

with open(os.path.join(ROOT, "tests", "e2e", "gateway.sh"), encoding="utf-8") as f:
    script = f.read()
found = re.search(r"\nask\(\) \{\n.*?python3 -c '\n(.*?)\n' \"\$GW\" ", script, re.S)
if not found:
    print("FAIL  the client's code could not be found in tests/e2e/gateway.sh: ask() and its python3 -c")
    sys.exit(1)
client = found.group(1)

failures = []


def case(name, problems):
    if problems:
        failures.append(name)
        print("FAIL  %s: %s" % (name, "; ".join(problems)))
    else:
        print("PASS  %s" % name)


with tempfile.TemporaryDirectory(prefix="gateway-ask-") as work:
    path = os.path.join(work, "client.py")
    with open(path, "w", encoding="utf-8") as f:
        f.write(client + "\n")
    # Port 1 on this machine: nothing listens there, so the request fails at once and with no HTTP answer.
    r = subprocess.run([sys.executable, path, "http://127.0.0.1:1", "made-up", "", "0"],
                       input="", capture_output=True, text=True, timeout=60)
    out = r.stdout.strip()

problems = []
if r.returncode != 0:
    problems.append("the client ended %d: %s" % (r.returncode, r.stderr.strip()[-200:]))
code, _, who = out.partition(" ")
if code != "0":
    problems.append("the line does not start with 0, the status of no HTTP answer: %r" % out)
# Which refusal it is depends on where this runs: "Connection refused" on a
# runner, "Operation not permitted" in a sandbox that lets nothing connect.
# Either way the line has to name the cause's own kind and its errno.
if not re.fullmatch(r"URLError \([A-Za-z]+Error, errno \d+: \[Errno \d+\] .+\)", who):
    problems.append("the cause and its errno are not said: %r" % out)
if len(out.splitlines()) != 1:
    problems.append("more than one line: %r" % out)
case("A. nothing listens: one line, 0, the kind of error, its cause and errno", problems)

# One request, one answer: a check that asked again would turn a red first request green.
problems = []
if client.count("urlopen(") != 1 or re.search(r"\b(for|while)\b[^\n]*:\s*$", client, re.M) or "sleep" in client:
    problems.append("the client asks more than once, or waits, before it answers")
case("B. the client asks once and does not wait", problems)

sys.exit(1 if failures else 0)
