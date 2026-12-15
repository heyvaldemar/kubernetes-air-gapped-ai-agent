#!/usr/bin/env python3
"""Every script that is run by its path can be run: it is there, and it is executable.

A workflow step, a Makefile recipe or a script that says ./tests/e2e/x.sh, or
"$ROOT/scripts/x.sh", asks the kernel to start that file. A file whose mode in
git is 100644 is refused there with "Permission denied", exit 126, whatever
its first line says. No other check reads a file's mode, and a script that
only CI's paid runs call is first started by one of them: AWS run 49629360411
stopped at tests/e2e/aws-first-instant.sh, which had been written, read and
held by static checks, and never started.

The rule reads the workflows, the Makefile and every shell script under
scripts/ and tests/. A path is run by itself unless the word before it hands
it to something else that reads it: a shell or an interpreter (bash, python3,
"$BASH"), a dot or `source`, a tool that reads files (cat, grep, shellcheck),
an option, or an assignment it is the value of. Whatever is left must exist
and be executable. A file that is only sourced or only handed to an
interpreter may keep mode 100644.

    runnable.py            the cases below, then the tree this file is in
    runnable.py <root>     the tree under <root> alone

The cases are trees made up here: each is the rule shown what it must refuse
and what it must leave alone.
"""
import os
import re
import stat
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# ./path or $ROOT/path, ending in .sh or .py, with or without a quote before it.
PATH = re.compile(r"""(?P<quote>["']?)(?P<base>\./|\$ROOT/|\$\{ROOT\}/)(?P<path>[A-Za-z0-9_][A-Za-z0-9_./-]*\.(?:sh|py))(?![A-Za-z0-9_.-])""")
# The word before the path hands the file to something that reads it.
READERS = {
    ".", "source", "bash", "sh", "python3", "python", "BASH",
    "cat", "grep", "sed", "awk", "head", "tail", "wc", "sort", "diff", "cmp", "shellcheck",
    "chmod", "cp", "mv", "rm", "ls", "test", "[", "[[",
}


def where(root):
    """The files whose commands are read: workflows, the Makefile, and shell scripts under scripts/ and tests/."""
    out = []
    flows = os.path.join(root, ".github", "workflows")
    if os.path.isdir(flows):
        out += [os.path.join(flows, f) for f in sorted(os.listdir(flows)) if f.endswith((".yml", ".yaml"))]
    if os.path.isfile(os.path.join(root, "Makefile")):
        out.append(os.path.join(root, "Makefile"))
    for top in ("scripts", "tests"):
        for folder, _, files in sorted(os.walk(os.path.join(root, top))):
            out += [os.path.join(folder, f) for f in sorted(files) if f.endswith(".sh")]
    return out


def run_by_path(line):
    """The paths a line runs by themselves."""
    if line.lstrip().startswith("#"):
        return []
    found = []
    for m in PATH.finditer(line):
        before = line[:m.start()]
        # Part of a longer word: a value (X=./a.sh, --file=./a.sh), or the tail of another path.
        if before and not before[-1].isspace() and before[-1] not in "(;|&!{`":
            continue
        words = before.split()
        raw = words[-1] if words else ""
        # The command inside the word: python3 in table="$(python3, BASH in "$BASH", . in '.
        parts = [p for p in re.split(r"""["'`(<$={}]+""", raw) if p]
        word = parts[-1] if parts else ""
        if word in READERS or raw.startswith("-") or (raw.endswith(":") and raw != "run:"):
            continue
        found.append(m.group("path"))
    return found


def wrong(root):
    """Each path run by itself that is missing or cannot be executed, with the file and line that runs it."""
    bad = []
    for path in where(root):
        try:
            lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
        except OSError:
            continue
        for number, line in enumerate(lines, 1):
            for target in run_by_path(line):
                full = os.path.normpath(os.path.join(root, target))
                place = "%s:%d" % (os.path.relpath(path, root), number)
                if not os.path.isfile(full):
                    bad.append("%s runs ./%s, and there is no such file" % (place, target))
                elif not os.stat(full).st_mode & stat.S_IXUSR:
                    bad.append("%s runs ./%s, which is not executable (mode %o): the kernel refuses it, exit 126"
                               % (place, target, stat.S_IMODE(os.stat(full).st_mode)))
    return bad


def tree(files):
    """A made-up tree: {path: (mode, text)}."""
    root = tempfile.mkdtemp(prefix="runnable-")
    for path, (mode, text) in files.items():
        full = os.path.join(root, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(full, mode)
    return root


def cases():
    flow = ".github/workflows/run.yml"
    step = "jobs:\n  a:\n    steps:\n      - name: one\n        run: |\n          %s\n"
    script = "#!/usr/bin/env bash\necho hello\n"
    made = [
        # (letter, what, files, how many the rule must refuse)
        ("A", "a workflow runs a script that is not executable", {flow: (0o644, step % "./tests/e2e/check.sh strict"), "tests/e2e/check.sh": (0o644, script)}, 1),
        ("A", "the same script, executable", {flow: (0o644, step % "./tests/e2e/check.sh strict"), "tests/e2e/check.sh": (0o755, script)}, 0),
        ("B", "a workflow runs a script that is not there", {flow: (0o644, step % "./tests/e2e/chekc.sh"), "tests/e2e/check.sh": (0o755, script)}, 1),
        ("C", "variables set before the script do not hide it",
         {flow: (0o644, step % 'REGISTRY="$(terraform -chdir=aws output -raw registry)" REGION="$AWS_REGION" ./tests/e2e/check.sh standard'),
          "tests/e2e/check.sh": (0o644, script)}, 1),
        ("C", "a step whose run is one line", {flow: (0o644, "jobs:\n  a:\n    steps:\n      - name: one\n        run: ./tests/e2e/check.sh\n"), "tests/e2e/check.sh": (0o644, script)}, 1),
        ("C", "after a pipe, in an if, and after &&",
         {flow: (0o644, step % "if ./a.sh; then true; fi\n          echo x | ./b.sh && ./c.sh"),
          "a.sh": (0o644, script), "b.sh": (0o644, script), "c.sh": (0o644, script)}, 3),
        ("D", "a script handed to bash may keep mode 644", {flow: (0o644, step % "bash ./tests/static/rule.sh"), "tests/static/rule.sh": (0o644, script)}, 0),
        ("D", "a script handed to python3", {flow: (0o644, step % "python3 ./tests/static/rule.py --total"), "tests/static/rule.py": (0o644, "print(1)\n")}, 0),
        ("D", "a script another one sources", {"scripts/a.sh": (0o755, '#!/usr/bin/env bash\n. "$ROOT/scripts/lib.sh"\nsource ./scripts/lib.sh\n'), "scripts/lib.sh": (0o644, "x=1\n")}, 0),
        ("D", "a path that is a value, or an argument of a tool that reads it",
         {"scripts/a.sh": (0o755, '#!/usr/bin/env bash\nrule="$ROOT/scripts/lib.sh"\ncat "$ROOT/scripts/lib.sh"\nkubectl create configmap c --from-file="$ROOT/scripts/lib.py"\n'),
          "scripts/lib.sh": (0o644, "x=1\n"), "scripts/lib.py": (0o644, "x = 1\n")}, 0),
        ("E", "a script runs another by $ROOT, not executable",
         {"scripts/a.sh": (0o755, '#!/usr/bin/env bash\nMODEL="$MODEL" "$ROOT/scripts/serve.sh"\n'), "scripts/serve.sh": (0o644, script)}, 1),
        ("E", "a script runs another by $ROOT in a test, with ! and a variable before it",
         {"tests/e2e/a.sh": (0o755, '#!/usr/bin/env bash\nif ! BUNDLE="$STATE/x" "$ROOT/scripts/bundle.sh" load >/dev/null 2>&1; then exit 1; fi\n'),
          "scripts/bundle.sh": (0o644, script)}, 1),
        ("F", "a Makefile recipe runs a script that is not executable", {"Makefile": (0o644, "check:\n\t./scripts/validate.sh\n"), "scripts/validate.sh": (0o644, script)}, 1),
        ("F", "a Makefile's $(shell ...)", {"Makefile": (0o644, "BIN := $(shell ./scripts/install-tools.sh)\n"), "scripts/install-tools.sh": (0o644, script)}, 1),
        ("G", "a comment that names a script runs nothing", {flow: (0o644, step % "# ./tests/e2e/gone.sh would go here"), "scripts/a.sh": (0o755, "#!/usr/bin/env bash\n# see ./scripts/gone.sh\n")}, 0),
    ]
    failed = 0
    import shutil
    for letter, what, files, want in made:
        root = tree(files)
        try:
            got = wrong(root)
        finally:
            shutil.rmtree(root, ignore_errors=True)
        ok = len(got) == want
        failed += not ok
        print("%s  %s  %s: %d refused, %d wanted%s" % ("PASS" if ok else "FAIL", letter, what, len(got), want, "" if ok else " (%s)" % "; ".join(got)))
    return failed


def main(argv):
    if len(argv) == 2:
        bad = wrong(argv[1])
        print("\n".join(bad))
        return 1 if bad else 0
    failed = cases()
    bad = wrong(ROOT)
    for line in bad:
        print("FAIL  T  %s" % line)
    if not bad:
        print("PASS  T  this tree: every script run by its path is there and executable")
    return 1 if failed or bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
