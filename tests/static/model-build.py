#!/usr/bin/env python3
"""scripts/model.sh build, run whole, when the build or the push fails.

The model's image is built reproducibly and held to the digest models.lock
pins. When the build itself failed, the script used to go on and say "built as
; ... The build is not reproducible, or the pin is stale" of an image that was
never built: e2e run 50583323455, where the registry answered 502 while
BuildKit was pulled. That way through the script is taken only when something
outside has failed, so it is taken here first: a copy of the script, started
by its path in a tree made up for it, with a docker, a curl and an oras that
end as each case says.

    tests/static/model-build.py

It shows what the script says and how it ends when the build fails, when the
push fails, when the digest differs from the pin and when all is well, that
the image is built from a file of mode 0644 whatever umask the download ran
under, and how patiently the model is downloaded. It builds nothing.
"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BUILT = "sha256:" + "a" * 64
OTHER = "sha256:" + "b" * 64
FILE = b"made up\n"

DOCKER = r"""#!/usr/bin/env bash
# A docker made up for tests/static/model-build.py.
printf 'docker %s\n' "$*" >>"$FAKE/calls"
case "${1:-} ${2:-}" in
  "buildx build")
    if [ -e "$FAKE/build-fails" ]; then
      echo 'ERROR: failed to build: unknown: failed to copy: httpReadSeeker: failed open: unexpected status from GET request: 502 Bad Gateway' >&2
      exit 1
    fi
    # The mode the model file has when the image is built: the image keeps it.
    printf 'build-mode %s\n' "$(python3 -c 'import os,sys; print("%o" % (os.stat(sys.argv[1]).st_mode & 0o777))' "${@: -1}/model.gguf")" >>"$FAKE/calls"
    dest=""
    for a in "$@"; do case "$a" in type=oci,dest=*) dest="${a#type=oci,dest=}"; dest="${dest%%,*}" ;; esac; done
    d="$(mktemp -d "$FAKE/layout.XXXXXX")"
    printf '{"imageLayoutVersion":"1.0.0"}' >"$d/oci-layout"
    printf '{"manifests":[{"digest":"%s"}]}' "$(cat "$FAKE/digest")" >"$d/index.json"
    tar -cf "$dest" -C "$d" .
    ;;
  *) : ;;
esac
"""
CURL = r"""#!/usr/bin/env bash
# A curl made up for tests/static/model-build.py: it writes the made-up file where -o says,
# as an Ubuntu user's own process does, with umask 0002 (a file of mode 0664).
printf 'curl %s\n' "$*" >>"$FAKE/calls"
umask 0002
out=""
while [ "$#" -gt 0 ]; do case "$1" in -o) out="$2"; shift ;; esac; shift; done
printf 'made up\n' >"$out"
"""
ORAS = r"""#!/usr/bin/env bash
# An oras made up for tests/static/model-build.py.
printf 'oras %s\n' "$*" >>"$FAKE/calls"
if [ -e "$FAKE/push-fails" ]; then
  echo 'Error from destination registry: stream error: stream ID 15; INTERNAL_ERROR; received from peer' >&2
  exit 1
fi
"""


def run(build_fails=False, push_fails=False, pinned=BUILT):
    """Run a copy of the script once; its exit code, what it printed, and what it called."""
    with tempfile.TemporaryDirectory(prefix="model-build-") as work:
        root = os.path.join(work, "root")
        os.makedirs(os.path.join(root, "scripts"))
        os.makedirs(os.path.join(root, "models"))
        script = os.path.join(root, "scripts", "model.sh")
        shutil.copy(os.path.join(ROOT, "scripts", "model.sh"), script)
        os.chmod(script, 0o700)
        shutil.copy(os.path.join(ROOT, "models", "Dockerfile"), os.path.join(root, "models", "Dockerfile"))
        fake = os.path.join(work, "fake")
        os.makedirs(os.path.join(fake, "bin"))
        for name, body in (("docker", DOCKER), ("curl", CURL), ("oras", ORAS)):
            path = os.path.join(fake, "bin", name)
            with open(path, "w", encoding="utf-8") as f:
                f.write(body)
            os.chmod(path, 0o700)
        open(os.path.join(fake, "calls"), "w", encoding="utf-8").close()
        with open(os.path.join(fake, "digest"), "w", encoding="utf-8") as f:
            f.write(BUILT)
        if build_fails:
            open(os.path.join(fake, "build-fails"), "w", encoding="utf-8").close()
        if push_fails:
            open(os.path.join(fake, "push-fails"), "w", encoding="utf-8").close()
        lock = os.path.join(work, "models.lock")
        with open(lock, "w", encoding="utf-8") as f:
            f.write("made-up https://example.invalid/made-up.gguf %s Apache-2.0 %s\n" % (hashlib.sha256(FILE).hexdigest(), pinned))
        env = dict(os.environ, PATH=os.path.join(fake, "bin") + os.pathsep + os.environ["PATH"], FAKE=fake,
                   MODEL="made-up", MODELS_LOCK=lock, TMPDIR=work)
        r = subprocess.run([script, "build"], cwd=root, env=env, capture_output=True, text=True, timeout=60)
        with open(os.path.join(fake, "calls"), encoding="utf-8") as f:
            calls = f.read().splitlines()
        return r.returncode, r.stdout + r.stderr, calls


failures = []


def case(name, problems):
    if problems:
        failures.append(name)
        print("FAIL  %s: %s" % (name, "; ".join(problems)))
    else:
        print("PASS  %s" % name)


FALSE_VERDICT = "not reproducible"

# A. The build itself fails: said, and no verdict on a build that never was.
code, out, calls = run(build_fails=True)
problems = []
if code == 0:
    problems.append("it ended 0")
if "the image was not built" not in out:
    problems.append("the run does not say the image was not built: %s" % out.strip().splitlines()[-2:])
if FALSE_VERDICT in out or "built as" in out:
    problems.append("it gives a verdict on a build that never was: %s" % [l for l in out.splitlines() if "built as" in l or FALSE_VERDICT in l])
if any(c.startswith("oras ") for c in calls):
    problems.append("it went on to push")
case("A. the build fails: the script says so, pushes nothing and says nothing of reproducibility", problems)

# B. The image is built and the push fails: said, with the digest, and no verdict.
code, out, calls = run(push_fails=True)
problems = []
if code == 0:
    problems.append("it ended 0")
if ("built as %s and not pushed" % BUILT) not in out:
    problems.append("the run does not say what was built and not pushed: %s" % out.strip().splitlines()[-2:])
if FALSE_VERDICT in out:
    problems.append("it says the build is not reproducible")
case("B. the push fails: the script says what was built and not pushed, and nothing of reproducibility", problems)

# C. Built and pushed, and the digest is not the pinned one: the real verdict, with the digest it built.
code, out, calls = run(pinned=OTHER)
problems = []
if code != 1:
    problems.append("it ended %d" % code)
if ("made-up built as %s; models/models.lock pins %s. The build is not reproducible, or the pin is stale." % (BUILT, OTHER)) not in out:
    problems.append("the verdict does not name both digests: %s" % out.strip().splitlines()[-2:])
case("C. the built digest is not the pinned one: the verdict, with both digests, and 1", problems)

# D. All is well.
code, out, calls = run()
problems = []
if code != 0:
    problems.append("it ended %d: %s" % (code, out.strip().splitlines()[-2:]))
if ("== registry.boundary.internal:5000/models/made-up@%s" % BUILT) not in out:
    problems.append("the built image is not named: %s" % out.strip().splitlines()[-2:])
if not any(c.startswith("oras cp ") for c in calls):
    problems.append("nothing was pushed")
case("D. built, pushed and as pinned: 0", problems)

# E. The file was downloaded under umask 0002, as an Ubuntu user's own process
# makes it (mode 0664). The image keeps the file's mode, so its digest follows
# the machine's umask unless the script sets the mode itself: the pin is the
# image of a 0644 file.
code, out, calls = run()
modes = [c.split()[1] for c in calls if c.startswith("build-mode ")]
problems = []
if modes != ["644"]:
    problems.append("the image was built from a file of mode %s, not 644" % (modes or "none"))
case("E. downloaded under umask 0002: the image is built from a file of mode 0644", problems)

# F. A download that fails with a server error is tried again, patiently:
# Hugging Face answered 504 four times in a row on 2026-12-23.
curls = [c for c in calls if c.startswith("curl ")]
problems = []
if len(curls) != 1:
    problems.append("curl was called %d times, not once" % len(curls))
elif "--retry 8 --retry-delay 15 --retry-max-time 300" not in curls[0]:
    problems.append("curl is not told to retry 8 times, 15 seconds apart, for 5 minutes at most: %s" % curls[0])
case("F. the download retries 8 times, 15 seconds apart, for 5 minutes at most", problems)

sys.exit(1 if failures else 0)
