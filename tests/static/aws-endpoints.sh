#!/usr/bin/env bash
# tests/static/aws-endpoints.sh - what the AWS run says of an answer that came
# through a VPC endpoint (ADR 27), on answers made up here: no cluster, no
# account, no cost. tests/e2e/aws-endpoints.sh is the rule; tests/e2e/aws.sh
# calls it for the S3 gateway endpoint and for ECR's. Run by static check
# "endpoints".
#
# Each case is what S3 or the kubelet answered, and what the rule must say.
#
#   A  S3 answered 403 for a public object in a bucket that is not ECR's:
#      the refusal (the control: the rule does not refuse everything)
#   B  S3 answered 200: the violation, an endpoint that gives every bucket.
#      It is what a run with endpoint_policies off shows
#   C  S3 gave no answer: not a refusal. A dead path must not pass for a
#      closed one
#   D  S3 answered 404, 301 or 503: neither the refusal nor the object
#   E  the pull failed with 403 Forbidden: the refusal
#   F  the pod ran: the violation, endpoints that give every repository the
#      node's role can read
#   G  the pull failed because the image or its repository is not there, or
#      for a reason nobody named: not a refusal; the plant was never loaded.
#      The kubelet's words are read, never a bare 403: an image digest can
#      have one among its digits
#   H  the pull failed on a timeout or a name that did not resolve: not a
#      refusal
#   I  the pull failed with 401: a credential that failed is not the
#      endpoint's policy
#   J  the pod is still Pending with nothing said when the wait ends: not a
#      refusal
#   K  ImagePullBackOff with the kubelet's 403 behind it: the refusal, as E
#   L  a pull that failed with no reason named: not a refusal
#   M  a kind of answer the rule has no line for: refused, never passed
#   N  the run itself: tests/e2e/aws.sh asks the rule for S3 from the pod
#      and from the node and for the pull, holds the object to be public
#      from outside the VPC, and the plant to be in its repository
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=tests/e2e/aws-endpoints.sh
. "$ROOT/tests/e2e/aws-endpoints.sh"
results=(); failed=0
pass() { results+=("PASS  $1"); }
fail() { results+=("FAIL  $1"); failed=1; }

# expect <case> <PASS|FAIL> <text> <the rule's arguments>
expect() {
  local name="$1" want="$2" text="$3" got
  shift 3; got="$(endpoint_verdict "$@" | cut -f1)"
  if [ "$got" = "$want" ]; then pass "$name: $text"; else fail "$name: $text (the rule said '${got:-nothing}', not '$want')"; fi
}

forbidden='Failed to pull image "123456789012.dkr.ecr.us-east-1.amazonaws.com/reference-platform-airgap-1-outside/docker.io/library/busybox@sha256:0000": failed to pull and unpack image: failed to resolve reference: unexpected status from HEAD request to https://123456789012.dkr.ecr.us-east-1.amazonaws.com/v2/reference-platform-airgap-1-outside/docker.io/library/busybox/manifests/sha256:0000: 403 Forbidden'

expect A PASS "S3 answering 403 for a public object in a bucket that is not ECR's is the refusal" s3 403
expect B FAIL "S3 answering 200 is an endpoint that gives every bucket" s3 200
expect C FAIL "no answer from S3 is not a refusal" s3 ""
for status in 404 301 503; do
  expect D FAIL "S3 answering $status is neither the refusal nor the object" s3 "$status"
done
expect E PASS "a pull the kubelet says was refused with 403 Forbidden is the refusal" pull Pending ErrImagePull "$forbidden"
expect E PASS "the same refusal as a later containerd words it" pull Pending ErrImagePull \
  'Failed to pull image: failed to resolve reference: pulling from host 123456789012.dkr.ecr.us-east-1.amazonaws.com failed with status code [manifests sha256:0000]: 403 Forbidden'
expect E PASS "a refusal whose image digest has 404 and 401 among its digits is still the refusal" pull Pending ErrImagePull \
  'Failed to pull image "123456789012.dkr.ecr.us-east-1.amazonaws.com/x@sha256:a404b401c": unexpected status from HEAD request: 403 Forbidden'
expect F FAIL "a pod that ran pulled from a repository outside the run's path" pull Running "" ""
expect F FAIL "a pod that ran and ended pulled too" pull Succeeded "" ""
expect G FAIL "an image that is not there is not a refusal" pull Pending ErrImagePull \
  'Failed to pull image: failed to resolve reference: 123456789012.dkr.ecr.us-east-1.amazonaws.com/x@sha256:0000: not found'
expect G FAIL "a 404 from the registry is not a refusal" pull Pending ErrImagePull \
  'Failed to pull image: unexpected status from HEAD request to https://123456789012.dkr.ecr.us-east-1.amazonaws.com/v2/x/manifests/sha256:0000: 404 Not Found'
expect G FAIL "a repository that is not there is not a refusal, whatever else the kubelet says of access" pull Pending ErrImagePull \
  'Failed to pull image: pull access denied, repository does not exist or may require authorization'
expect G FAIL "a failure with 403 only among the digits of the image digest is not a refusal" pull Pending ErrImagePull \
  'Failed to pull image "123456789012.dkr.ecr.us-east-1.amazonaws.com/x@sha256:a403b": failed to pull and unpack image: unexpected EOF'
expect H FAIL "a pull that timed out is not a refusal" pull Pending ErrImagePull \
  'Failed to pull image: failed to do request: Head "https://123456789012.dkr.ecr.us-east-1.amazonaws.com/v2/x/manifests/sha256:0000": dial tcp 10.42.0.9:443: i/o timeout'
expect H FAIL "a registry name that did not resolve is not a refusal" pull Pending ImagePullBackOff \
  'Failed to pull image: dial tcp: lookup 123456789012.dkr.ecr.us-east-1.amazonaws.com: no such host'
expect I FAIL "a credential that failed is not the endpoint's policy" pull Pending ErrImagePull \
  'Failed to pull image: failed to authorize: unexpected status from HEAD request: 401 Unauthorized'
expect J FAIL "a pod still Pending with nothing said is not a refusal" pull Pending "" ""
expect J FAIL "a pod whose container is still being made is not a refusal" pull Pending ContainerCreating ""
expect K PASS "ImagePullBackOff with the kubelet's 403 behind it is the refusal" pull Pending ImagePullBackOff "$forbidden"
expect L FAIL "a pull that failed with no reason named is not a refusal" pull Pending ErrImagePull ""
expect M FAIL "an answer the rule has no line for is refused" sts 403

# N: the run itself asks the rule, with its controls beside it. The lines
# are looked for as they are written there, unexpanded.
e2e="$(cat "$ROOT/tests/e2e/aws.sh")"
holds() { if grep -qF -- "$2" <<<"$e2e"; then pass "N: tests/e2e/aws.sh $1"; else fail "N: tests/e2e/aws.sh does not: $1"; fi; }
# shellcheck disable=SC2016
{
  holds "reads the rule" '. "$ROOT/tests/e2e/aws-endpoints.sh"'
  holds "asks S3 from the pod and from the node" 'for pod in probe probe-node; do verdict="$(endpoint_verdict s3 "$(s3_status "$pod")")"'
  holds "holds the object to be public from outside the VPC" 'if [ "$outside" = 200 ]; then pass "control: from outside the VPC, S3 gives'
  holds "asks for the pull" 'verdict="$(endpoint_verdict pull "$phase" "$reason" "$message")"'
  holds "holds the plant to be in its repository" 'pass "control: the repository outside the run'"'"'s path holds busybox by the same digest'
}

printf '%s\n' "${results[@]}"
exit "$failed"
