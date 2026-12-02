#!/usr/bin/env bash
# tests/e2e/nodeloss-networking.sh - what the networking of the node that came
# back must look like (ADR 20). Sourced by tests/e2e/nodeloss.sh, and run on
# lines made up for it by static check "nodeloss"
# (tests/static/nodeloss-networking.sh), which shows it each way it must say no.
#
# A node's own networking is the DaemonSet pods that give it a way to reach a
# Service: kube-proxy, and kindnet on kind or aws-node on EKS. They must start
# once and stay up. What "once" counts from depends on what came back:
#
#   kind  the same container started again, with the same pods in it. Each of
#         their containers restarts once when the node is started again, so the
#         baseline is the count before the loss and one more is allowed; a
#         second start is a crash. Before scripts/kind-host.sh, kube-proxy on
#         that node failed to start several times in each ubuntu-26.04 run
#         whose cluster was looked at ("too many open files").
#   aws   a new instance, which the node group launches in the lost one's
#         place. Its pods are new, so the baseline is zero and none is allowed:
#         a pod that has restarted on a node that is minutes old has crashed.
#         kube-proxy and aws-node must also be Ready, since the node is only
#         as closed and as reachable as they make it.
#
# networking_refusal <mode> <before> <now>
#   <mode>    kind or aws
#   <before>  the lost node's lines, "<pod> <restarts> <ready>", as
#             node_restarts printed them before the loss; not read on aws
#   <now>     the node that came back's, the same way
# Prints one line for each thing that is wrong, "<what><TAB><pod><TAB><text>",
# what being missing (no such pod on the node), restarted, notready or
# unreadable (a count that is not a number), or unknown for a mode this has no
# rule for. Prints nothing when the networking is as it should be.
networking_refusal() {
  local mode="$1" before="$2" now="$3" required allowed need_ready name found pod n ready b bp bn
  case "$mode" in
    kind) required="kube-proxy kindnet"; allowed=1; need_ready=no ;;
    aws) required="kube-proxy aws-node"; allowed=0; need_ready=yes; before="" ;;
    *) printf 'unknown\t-\tno rule for mode "%s"\n' "$mode"; return 0 ;;
  esac
  for name in $required; do
    found=0
    while read -r pod n ready; do
      [[ "$pod" =~ ^${name}-[a-z0-9]+$ ]] || continue
      found=1
      if ! [[ "$n" =~ ^[0-9]+$ ]]; then printf 'unreadable\t%s\trestarts "%s" is not a number\n' "$pod" "$n"; continue; fi
      b=0
      while read -r bp bn _; do [ "$bp" = "$pod" ] && [[ "$bn" =~ ^[0-9]+$ ]] && b="$bn"; done <<<"$before"
      [ $((n - b)) -le "$allowed" ] || printf 'restarted\t%s\t%s times since the loss\n' "$pod" "$((n - b))"
      [ "$need_ready" = no ] || [ "$ready" = True ] || printf 'notready\t%s\tis not Ready\n' "$pod"
    done <<<"$now"
    [ "$found" = 1 ] || printf 'missing\t-\tno %s pod on the node\n' "$name"
  done
  return 0
}
