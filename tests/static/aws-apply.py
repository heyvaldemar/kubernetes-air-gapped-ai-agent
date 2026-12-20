#!/usr/bin/env python3
"""scripts/aws-apply.sh, run whole against a terraform made up for it.

The AWS run's first apply is run once more when ECR alone stopped it: a read
of a repository's tags, straight after the repository was made, answered with
RepositoryNotFoundException (run 50584101329). That second apply must not
become a way for any other failure to pass, and it is taken only by a run that
has just failed on a billed account. So it is taken here first: the script is
started by its path with a terraform that ends as each case says.

    tests/static/aws-apply.py

It shows when the apply is run a second time and when it is not, with what
arguments, and how the script ends. It shows nothing about AWS.
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TERRAFORM = r"""#!/usr/bin/env bash
# A terraform made up for tests/static/aws-apply.py: each call ends as the
# next line of its plan says, and writes down what it was called with.
n="$(wc -l <"$TF_FAKE/calls" | tr -d ' ')"
printf '%s\n' "$*" >>"$TF_FAKE/calls"
n=$((n + 1))
cat "$TF_FAKE/out-$n" 2>/dev/null
exit "$(cat "$TF_FAKE/code-$n" 2>/dev/null || echo 97)"
"""

# The lines Terraform wrote in run 50584101329, byte for byte in their colours,
# with a made-up account and run. Terraform colours its output whether or not
# a terminal reads it, so a script that looked for "Error: " at the start of a
# line of the raw output would never find one.
R, B, RED = "\x1b[0m", "\x1b[1m", "\x1b[31m"


def block(error, where, colours=True):
    """One error as Terraform writes it: its box, its first line, and where it is from."""
    if not colours:
        return "╷\n│ Error: %s\n│ \n│   with %s,\n│ \n╵\n" % (error, where)
    bar = RED + "│" + R + " " + R
    return (RED + "╷" + R + R + "\n" + bar + B + RED + "Error: " + R + R + B + error + R + "\n" + bar + "\n"
            + bar + R + "  with " + where + ",\n" + bar + "\n" + RED + "╵" + R + R + "\n")


MISSED = ("listing tags for ECR (Elastic Container Registry) Repository "
          "(arn:aws:ecr:us-east-1:000000000000:repository/made-up/docker.io/hashicorp/vault): operation error ECR: "
          "ListTagsForResource, https response error StatusCode: 400, RequestID: 00000000-0000-0000-0000-000000000000, "
          "RepositoryNotFoundException: The repository with name 'made-up/docker.io/hashicorp/vault' does not exist "
          "in the registry with id '000000000000'")
MADE = R + B + 'aws_eks_addon.after_nodes["coredns"]: Creation complete after 14s [id=made-up:coredns]' + R + "\n"
MISS = MADE + block(MISSED, 'aws_ecr_repository.this["docker.io/hashicorp/vault"]')
MISS_PLAIN = block(MISSED, 'aws_ecr_repository.this["docker.io/hashicorp/vault"]', colours=False)
OTHER = block("creating EKS Node Group (made-up:made-up-node): operation error EKS: CreateNodegroup, https response "
              "error StatusCode: 400, InvalidParameterException: made up for a test", "aws_eks_node_group.this")
# An error that only speaks of the miss, further on in its line, is another error.
NAMES_IT = block("creating EKS Add-On (made-up:coredns): made up for a test, after RepositoryNotFoundException "
                 "listing tags for ECR (Elastic Container Registry) Repository elsewhere",
                 'aws_eks_addon.after_nodes["coredns"]')
DONE = "Apply complete! Resources: 1 added, 0 changed, 0 destroyed.\n"
ARGS = ["-input=false", "-auto-approve", "-var-file=/made/up/run.tfvars.json"]


def run(plan):
    """Run the script with a terraform that ends as `plan` says, call by call: [(code, output), ...]."""
    with tempfile.TemporaryDirectory(prefix="aws-apply-") as work:
        fake = os.path.join(work, "fake")
        os.makedirs(os.path.join(fake, "bin"))
        terraform = os.path.join(fake, "bin", "terraform")
        with open(terraform, "w", encoding="utf-8") as f:
            f.write(TERRAFORM)
        os.chmod(terraform, 0o700)
        open(os.path.join(fake, "calls"), "w", encoding="utf-8").close()
        for n, (code, out) in enumerate(plan, 1):
            with open(os.path.join(fake, "out-%d" % n), "w", encoding="utf-8") as f:
                f.write(out)
            with open(os.path.join(fake, "code-%d" % n), "w", encoding="utf-8") as f:
                f.write("%d\n" % code)
        env = dict(os.environ, PATH=os.path.join(fake, "bin") + os.pathsep + os.environ["PATH"], TF_FAKE=fake,
                   TMPDIR=work)
        r = subprocess.run([os.path.join(ROOT, "scripts", "aws-apply.sh")] + ARGS, cwd=ROOT, env=env,
                           capture_output=True, text=True, timeout=60)
        with open(os.path.join(fake, "calls"), encoding="utf-8") as f:
            calls = f.read().splitlines()
        left = [name for name in os.listdir(work) if name.startswith("aws-apply.")]
        return r.returncode, r.stdout + r.stderr, calls, left


failures = []


def case(name, plan, code, calls, warned):
    got, out, made, left = run(plan)
    problems = []
    if got != code:
        problems.append("it ended %d, not %d" % (got, code))
    if len(made) != calls:
        problems.append("terraform was called %d times, not %d" % (len(made), calls))
    want = "-chdir=%s apply %s" % (os.path.join(ROOT, "aws"), " ".join(ARGS))
    if any(call != want for call in made):
        problems.append("terraform was not called as the first time: %s" % made)
    if ("::warning::" in out) != warned:
        problems.append("a second apply %s said aloud" % ("is not" if warned else "was"))
    if left:
        problems.append("its log is left behind: %s" % left)
    if problems:
        failures.append(name)
        print("FAIL  %s: %s" % (name, "; ".join(problems)))
    else:
        print("PASS  %s" % name)


if not os.access(os.path.join(ROOT, "scripts", "aws-apply.sh"), os.X_OK):
    print("FAIL  X  scripts/aws-apply.sh is not executable: the workflow starts it by its path")
    sys.exit(1)
print("PASS  X  scripts/aws-apply.sh is executable")

case("A. the apply ends 0: once, 0", [(0, DONE)], 0, 1, False)
case("B. ECR's miss alone, then 0: twice, said aloud, 0", [(1, MISS), (0, DONE)], 0, 2, True)
case("C. another error: once, 1", [(1, OTHER)], 1, 1, False)
case("D. ECR's miss beside another error: once, 1", [(1, MISS + OTHER)], 1, 1, False)
case("E. ECR's miss twice: twice and no more, 1", [(1, MISS), (1, MISS), (0, DONE)], 1, 2, True)
case("F. ECR's miss, then another error: twice, the second apply's end, 3", [(1, MISS), (3, OTHER)], 3, 2, True)
case("G. ended 1 with no error written: once, 1", [(1, "killed\n")], 1, 1, False)
case("H. two repositories missed and nothing else, then 0: twice, 0", [(1, MISS + MISS), (0, DONE)], 0, 2, True)
case("I. ECR's miss with no colours, then 0: twice, 0", [(1, MISS_PLAIN), (0, DONE)], 0, 2, True)
case("J. an error that only names the miss in passing: once, 1", [(1, NAMES_IT)], 1, 1, False)

sys.exit(1 if failures else 0)
