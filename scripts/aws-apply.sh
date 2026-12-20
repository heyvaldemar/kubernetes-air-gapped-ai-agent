#!/usr/bin/env bash
# aws-apply.sh <arguments of terraform apply> - the AWS run's first apply
# (ADR 18), and one more when ECR alone made the first one stop.
#
# ECR now and then answers a read made straight after it created a repository
# with RepositoryNotFoundException. In run 50584101329 it did so for one
# repository of 26, read for its tags five seconds into the apply: Terraform
# built everything that does not hang on that repository, ended 1 thirteen
# minutes later, and a billed run was over with nothing asked of the cluster.
# The repository is in the state by then, marked to be made again, so a second
# apply replaces it and changes nothing else.
#
# One more apply, and only then: every error of the first has to be that one.
# Any other error, alone or beside it, ends this as the first apply ended, and
# so does the same miss a second time. A second apply is said aloud, as a
# warning on the run.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
log="$(mktemp "${TMPDIR:-/tmp}/aws-apply.XXXXXX")"
trap 'rm -f "$log"' EXIT

apply() {
  terraform -chdir="$ROOT/aws" apply "$@" 2>&1 | tee "$log"
  return "${PIPESTATUS[0]}"
}

apply "$@"
code=$?
[ "$code" = 0 ] && exit 0

# Terraform starts every error with "Error: ", behind the box it draws, and
# colours both even when nothing reads its output but a file: the colours go
# first, or no line would be seen to start with either.
plain="$(sed -E $'s/\x1b\\[[0-9;]*[A-Za-z]//g' "$log")"
errors="$(grep -c -E '^(│ )?Error: ' <<<"$plain")"
misses="$(grep -c -E '^(│ )?Error: listing tags for ECR \(Elastic Container Registry\) Repository .*RepositoryNotFoundException' <<<"$plain")"
if [ "$errors" -gt 0 ] && [ "$errors" = "$misses" ]; then
  echo "::warning::terraform apply ended $code on ECR alone: $misses of its repositories, just made, was answered with RepositoryNotFoundException when its tags were read. Applying once more, and no more than once."
  apply "$@"
  exit $?
fi
exit "$code"
