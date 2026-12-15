#!/usr/bin/env bash
# tests/e2e/aws-endpoints.sh - what an answer through a VPC endpoint must look
# like for the endpoint's policy to have refused the request (ADR 27).
# Sourced by tests/e2e/aws.sh, and run on answers made up for it by static
# check "endpoints" (tests/static/aws-endpoints.sh), which shows it each way it
# must say no.
#
# Two requests are made through the endpoints for something their policies
# do not name, each from inside the VPC:
#
#   s3    a pod, and a pod on the node's network, ask S3 over plain HTTP for
#         one object that anybody on the internet may read, in a bucket that
#         is not ECR's. The object is public, so S3 itself has no reason to
#         say no: 403 is the gateway endpoint's policy, and 200 is an
#         endpoint that gives every bucket in the region.
#   pull  the node is asked to pull busybox from a repository of this same
#         account that is not under the run's path. The node's role may pull
#         from any repository (AWS's pull-only policy names "*"), so ECR
#         itself has no reason to say no: a pull refused with 403 is the ECR
#         endpoints' policy, and a pod that runs is an endpoint that gives
#         every repository the role can read.
#
# A refusal is only what is named here. No answer, a timeout, an object or
# an image that is not there and a credential that failed are each a FAIL:
# a dead path must not pass for a closed one.
#
# endpoint_verdict s3 <status>
#   <status>  the HTTP status S3 gave inside the VPC, or nothing
# endpoint_verdict pull <phase> <reason> <message>
#   <phase>    the pod's phase when the wait ended
#   <reason>   its container's waiting reason, or nothing
#   <message>  what the kubelet said of the pull, or nothing
# Prints one line, "<PASS|FAIL><TAB><what was seen>".
endpoint_verdict() {
  local kind="${1:-}" status phase reason message
  case "$kind" in
    s3)
      status="${2:-}"
      case "$status" in
        403) printf 'PASS\tS3 answered 403\n' ;;
        200) printf 'FAIL\tS3 answered 200 and gave the object\n' ;;
        "") printf 'FAIL\tS3 gave no answer, which is not a refusal\n' ;;
        *) printf 'FAIL\tS3 answered %s, which is neither the refusal nor the object\n' "$status" ;;
      esac
      ;;
    pull)
      phase="${2:-}" reason="${3:-}" message="${4:-}"
      if [ "$phase" = Running ] || [ "$phase" = Succeeded ]; then
        printf 'FAIL\tthe image was pulled and the pod ran\n'
      elif [ "$reason" != ErrImagePull ] && [ "$reason" != ImagePullBackOff ]; then
        printf 'FAIL\tthe pod neither ran nor failed its pull (phase "%s", waiting "%s"), which is not a refusal\n' "$phase" "$reason"
      # Read by its words, never by a bare number: an image's digest is
      # sixty-four hex digits, and 403 or 404 can be among them.
      elif grep -qiE 'not found|does not exist|manifest unknown|name unknown|unauthorized|timeout|timed out|no such host|connection refused' <<<"$message"; then
        printf 'FAIL\tthe pull failed for another reason than the endpoint (%s)\n' "$reason"
      elif grep -qiE '403 forbidden|denied|not authorized' <<<"$message"; then
        printf 'PASS\tthe pull was refused with 403\n'
      else
        printf 'FAIL\tthe pull failed and the kubelet named no refusal (%s)\n' "$reason"
      fi
      ;;
    *) printf 'FAIL\tno rule for "%s"\n' "$kind" ;;
  esac
  return 0
}
