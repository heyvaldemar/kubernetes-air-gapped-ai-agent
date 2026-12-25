#!/usr/bin/env python3
"""scripts/kubeconform-patient.sh, run whole with a kubeconform made up for each case.

validate.sh's kubeconform check fetches each kind's schema from
raw.githubusercontent.com, and on 2026-12-25 that host did not give two of
them (pull request 45's check, run 51739808054): "failed downloading schema",
with nothing wrong in the tree. The wrapper runs kubeconform again when that
is the only thing that went wrong, and lets everything else end the run at
once, so the check is given more time to reach its schemas and is not made
less strict. A failure of the host is taken only by a run that meets it, so it
is taken here first, with a kubeconform that answers as each case says.

    tests/static/kubeconform-patient.py

It shows a schema that downloads on the second try, a schema that never
downloads, a resource that is invalid, an invalid resource beside a failed
download, another error, a clean run, and that every try is given the same
arguments. It validates nothing.
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TRIES = 3

KUBECONFORM = r"""#!/usr/bin/env bash
# A kubeconform made up for tests/static/kubeconform-patient.py: the Nth call
# prints plan.N and ends with the code in plan.N.rc (the last plan repeats).
n=$(( $(cat "$FAKE/n" 2>/dev/null || echo 0) + 1 ))
echo "$n" >"$FAKE/n"
printf '%s\n' "$*" >>"$FAKE/args"
plan="$FAKE/plan.$n"
[ -e "$plan" ] || plan="$FAKE/plan.last"
cat "$plan"
exit "$(cat "$plan.rc")"
"""

DOWNLOAD = ('out/ops-estate.yaml - ResourceQuota shop failed validation: failed downloading schema at '
            'https://example.invalid/resourcequota-v1.json: Get "https://example.invalid/resourcequota-v1.json": EOF\n'
            'Summary: 126 resources found in 36 files - Valid: 124, Invalid: 0, Errors: 1, Skipped: 0\n')
INVALID = ('out/llama.yaml - Deployment llama is invalid: problem validating schema. Check JSON formatting: '
           'jsonschema: \'/spec/template/spec/containers/0\' does not validate\n'
           'Summary: 126 resources found in 36 files - Valid: 125, Invalid: 1, Errors: 0, Skipped: 0\n')
OTHER = ('out/gateway.yaml - Gateway edge failed validation: could not find schema for Gateway\n'
         'Summary: 126 resources found in 36 files - Valid: 125, Invalid: 0, Errors: 1, Skipped: 0\n')
CLEAN = 'Summary: 126 resources found in 36 files - Valid: 126, Invalid: 0, Errors: 0, Skipped: 0\n'


def run(*plans):
    """Run the wrapper once; its exit code, what it printed, how many times kubeconform ran, and with what."""
    with tempfile.TemporaryDirectory(prefix="kubeconform-patient-") as work:
        fake = os.path.join(work, "fake")
        os.makedirs(os.path.join(fake, "bin"))
        path = os.path.join(fake, "bin", "kubeconform")
        with open(path, "w", encoding="utf-8") as f:
            f.write(KUBECONFORM)
        os.chmod(path, 0o700)
        for i, (text, rc) in enumerate(plans, 1):
            name = "plan.%d" % i if i < len(plans) else "plan.last"
            for suffix, body in (("", text), (".rc", "%d\n" % rc)):
                with open(os.path.join(fake, name + suffix), "w", encoding="utf-8") as f:
                    f.write(body)
        env = dict(os.environ, PATH=os.path.join(fake, "bin") + os.pathsep + os.environ["PATH"], FAKE=fake,
                   KUBECONFORM_TRIES=str(TRIES), KUBECONFORM_RETRY_DELAY="0")
        r = subprocess.run([os.path.join(ROOT, "scripts", "kubeconform-patient.sh"), "-strict", "-cache", "c", "m.yaml"],
                           cwd=work, env=env, capture_output=True, text=True, timeout=60)
        calls = int(open(os.path.join(fake, "n"), encoding="utf-8").read())
        args = open(os.path.join(fake, "args"), encoding="utf-8").read().splitlines()
        return r.returncode, r.stdout + r.stderr, calls, args


failures = []


def case(name, problems):
    if problems:
        failures.append(name)
        print("FAIL  %s: %s" % (name, "; ".join(problems)))
    else:
        print("PASS  %s" % name)


# A. Two schemas did not download, and the second try has them: 0, after two runs.
code, out, calls, args = run((DOWNLOAD, 1), (CLEAN, 0))
problems = []
if code != 0:
    problems.append("it ended %d" % code)
if calls != 2:
    problems.append("kubeconform ran %d times, not 2" % calls)
if "trying again" not in out:
    problems.append("it does not say it is trying again")
case("A. a schema that did not download is fetched on the second try: 0", problems)

# B. A schema that is never there: tried TRIES times, then kubeconform's own failure.
code, out, calls, args = run((DOWNLOAD, 1))
problems = []
if code != 1:
    problems.append("it ended %d, not 1" % code)
if calls != TRIES:
    problems.append("kubeconform ran %d times, not %d" % (calls, TRIES))
if "failed downloading schema" not in out:
    problems.append("kubeconform's own words are not there")
case("B. a schema that never downloads: %d tries, then 1 with kubeconform's words" % TRIES, problems)

# C. A resource that does not validate: not tried again.
code, out, calls, args = run((INVALID, 1))
problems = []
if code != 1:
    problems.append("it ended %d, not 1" % code)
if calls != 1:
    problems.append("kubeconform ran %d times, not once" % calls)
case("C. an invalid resource ends the run at once: 1, one run", problems)

# D. A failed download beside an invalid resource: the invalid one decides.
code, out, calls, args = run((DOWNLOAD + INVALID, 1))
problems = []
if code != 1:
    problems.append("it ended %d, not 1" % code)
if calls != 1:
    problems.append("kubeconform ran %d times, not once" % calls)
case("D. a failed download beside an invalid resource ends the run at once: 1, one run", problems)

# E. Any other error: not tried again.
code, out, calls, args = run((OTHER, 1))
problems = []
if code != 1:
    problems.append("it ended %d, not 1" % code)
if calls != 1:
    problems.append("kubeconform ran %d times, not once" % calls)
case("E. an error that is not a download ends the run at once: 1, one run", problems)

# F. Nothing wrong: one run, 0.
code, out, calls, args = run((CLEAN, 0))
problems = []
if code != 0:
    problems.append("it ended %d" % code)
if calls != 1:
    problems.append("kubeconform ran %d times, not once" % calls)
case("F. a clean run is one run: 0", problems)

# G. Every try is given the arguments the caller gave.
code, out, calls, args = run((DOWNLOAD, 1))
problems = []
if args != ["-strict -cache c m.yaml"] * TRIES:
    problems.append("the tries were given %s" % args)
case("G. every try is given the caller's arguments", problems)

sys.exit(1 if failures else 0)
