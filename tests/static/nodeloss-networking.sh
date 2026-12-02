#!/usr/bin/env bash
# tests/static/nodeloss-networking.sh - what the node-loss drill says of the
# networking of the node that came back (ADR 20), on node_restarts lines made
# up here: no cluster, no account, no cost. tests/e2e/nodeloss-networking.sh is
# the rule; tests/e2e/nodeloss.sh calls it on kind and on AWS. Run by static
# check "nodeloss".
#
# Each case is the lines node_restarts prints, "<pod> <restarts> <Ready>",
# and what the rule must say of them.
#
#   A  AWS, a new instance, kube-proxy and aws-node Ready and never
#      restarted: nothing to say, whatever the node's other DaemonSet pods
#      (the EBS driver's) have restarted (the control: the rule does not
#      refuse everything, and judges the two it was asked about)
#   B  AWS, aws-node restarted once: refused. On kind that is the allowance;
#      on a new instance it is a crash, and the first AWS run with this check
#      is the one that tells which of the two the node group's nodes are
#   C  AWS, kube-proxy restarted three times: refused
#   D  AWS, aws-node not Ready: refused
#   E  AWS, no aws-node pod on the node: refused; a name that only starts the
#      same way (aws-node-termination-handler) is not aws-node
#   F  AWS, the baseline is zero whatever the lost node had: an aws-node pod
#      of the same name with one restart on the lost node does not make one
#      restart on the new one the first
#   G  AWS, a restart count that is not a number: refused
#   H  kind, each restarted once since the loss: nothing to say, the
#      allowance for a node started again
#   I  kind, kube-proxy restarted twice since the loss: refused
#   J  kind, the baseline is what the node had before the loss: 3 before and
#      4 after is the one restart; 3 before and 5 after is two
#   K  kind, no kindnet pod: refused (the check once passed on a list with
#      nothing in it)
#   L  a mode the rule has no line for: refused, never passed
#   N  kind, a DaemonSet pod beside kube-proxy and kindnet that restarted
#      twice since the loss: refused, as every DaemonSet pod of a kind node
#      was before AWS was asked
#   M  the drill itself: tests/e2e/nodeloss.sh asks the rule on every mode,
#      with the lost node's counts, and the comment above the call no longer
#      says AWS goes unchecked
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=tests/e2e/nodeloss-networking.sh
. "$ROOT/tests/e2e/nodeloss-networking.sh"
results=(); failed=0
pass() { results+=("PASS  $1"); }
fail() { results+=("FAIL  $1"); failed=1; }

# said <mode> <before> <now>: what the rule says, "<what> <pod>" a line.
said() { networking_refusal "$@" | cut -f1,2 | tr '\t' ' '; }
# expect <case> <what the rule must say, or nothing> <text> <mode> <before> <now>
expect() {
  local name="$1" want="$2" text="$3" got
  shift 3; got="$(said "$@")"
  if [ "$got" = "$want" ]; then pass "$name: $text"; else fail "$name: $text (the rule said '${got:-nothing}', not '${want:-nothing}')"; fi
}

new_ok=$'kube-proxy-x7k2p 0 True\naws-node-9fh4d 0 True\nebs-csi-node-q2w3e 4 True'
expect A "" "a new instance whose kube-proxy and aws-node are Ready and have never restarted passes" \
  aws "" "$new_ok"
expect B "restarted aws-node-9fh4d" "aws-node restarted once on a new instance is a crash" \
  aws "" $'kube-proxy-x7k2p 0 True\naws-node-9fh4d 1 True'
expect C "restarted kube-proxy-x7k2p" "kube-proxy restarted three times is refused" \
  aws "" $'kube-proxy-x7k2p 3 True\naws-node-9fh4d 0 True'
expect D "notready aws-node-9fh4d" "aws-node not Ready is refused" \
  aws "" $'kube-proxy-x7k2p 0 True\naws-node-9fh4d 0 False'
expect E "missing -" "a node with no aws-node pod is refused, and aws-node-termination-handler is not aws-node" \
  aws "" $'kube-proxy-x7k2p 0 True\naws-node-termination-handler-ab12c 0 True'
expect F "restarted aws-node-9fh4d" "the baseline on a new instance is zero, not what a pod of the same name had on the lost node" \
  aws $'kube-proxy-x7k2p 0 True\naws-node-9fh4d 1 True' $'kube-proxy-x7k2p 0 True\naws-node-9fh4d 1 True'
expect G "unreadable aws-node-9fh4d" "a restart count that is not a number is refused" \
  aws "" $'kube-proxy-x7k2p 0 True\naws-node-9fh4d  True'
kind_ok=$'kube-proxy-ab12c 1 True\nkindnet-cd34e 1 True'
expect H "" "a kind node started again, each of its pods restarted once, passes" \
  kind $'kube-proxy-ab12c 0 True\nkindnet-cd34e 0 True' "$kind_ok"
expect I "restarted kube-proxy-ab12c" "kube-proxy restarted twice on kind is a crash" \
  kind $'kube-proxy-ab12c 0 True\nkindnet-cd34e 0 True' $'kube-proxy-ab12c 2 True\nkindnet-cd34e 1 True'
expect J "restarted kube-proxy-ab12c" "on kind the baseline is the count before the loss: 3 to 4 is one restart, 3 to 5 is two" \
  kind $'kube-proxy-ab12c 3 True\nkindnet-cd34e 3 True' $'kube-proxy-ab12c 5 True\nkindnet-cd34e 4 True'
expect K "missing -" "a kind node with no kindnet pod is refused" \
  kind "" 'kube-proxy-ab12c 1 True'
expect L "unknown -" "a mode the rule has no line for is refused, not passed" \
  gcp "" "$new_ok"
expect N "restarted node-exporter-zz9yx" "a third DaemonSet pod on a kind node that restarted twice is a crash too" \
  kind $'kube-proxy-ab12c 0 True\nkindnet-cd34e 0 True\nnode-exporter-zz9yx 0 True' $'kube-proxy-ab12c 1 True\nkindnet-cd34e 1 True\nnode-exporter-zz9yx 2 True'

# M: the drill asks the rule on every mode, with the lost node's counts, and
# does not skip AWS. A rule nobody asks proves nothing.
drill="$ROOT/tests/e2e/nodeloss.sh"
# shellcheck disable=SC2016 # the drill's own text, with its $ signs
if grep -qF 'done < <(networking_refusal "$MODE" "$restarts_before" "$now")' "$drill" \
  && ! grep -qE '^if \[ -n "\$newnode" \] && \[ "\$MODE" = kind \]' "$drill" \
  && ! grep -qF 'no AWS run has had this check yet' "$drill" \
  && grep -qF '. "$ROOT/tests/e2e/nodeloss-networking.sh"' "$drill"; then
  pass "M: tests/e2e/nodeloss.sh sources the rule and asks it on kind and on AWS"
else
  fail "M: tests/e2e/nodeloss.sh does not ask networking_refusal on every mode, with the lost node's counts"
fi

printf '%s\n' "${results[@]}"
exit "$failed"
