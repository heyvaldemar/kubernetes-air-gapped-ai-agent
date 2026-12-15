#!/usr/bin/env bash
# tests/e2e/aws-first-instant.sh <standard|strict> - what a new pod reaches in
# its first instant on EKS, where the VPC CNI enforces NetworkPolicies (ADR 26,
# "On EKS"). AWS documents two modes. In standard, the default, a new pod
# starts with everything allowed until the node's agent has applied its
# policies. In strict it starts with everything denied. This measures the
# first and holds the second, by the method of netpol-first-instant on kind:
#
#   - a namespace whose policies refuse everything but one door, a canary pod
#     on TCP 8080, and a settled pod there that is shown to be refused first,
#     so the policy has been handled before any new pod is judged by it;
#   - pods that ask from their process's first instant, for seven seconds,
#     one loop per question: the API server, a pod in kube-system on a port no
#     policy allows (CoreDNS's metrics), a VPC endpoint by address, and the
#     canary. Each is new to its node by name: the node's agent keeps one set
#     of rules for every pod whose name is the same up to its last hyphen, so
#     a pod named like one before it would find the rules already there;
#   - pods named like one that is still running, for that second case;
#   - a pod in a namespace with no policy at all. In standard it is the
#     control: it must get every answer on its first try, so a silence
#     elsewhere is the policy's and not the probe's. In strict it is the
#     measure of what the mode asks of every pod off the host network.
#
# tests/e2e/first_instant.py reads the pods' logs and says what was seen. In
# standard the window is measured, not judged: AWS documents it. In strict a
# pod new to its node that got any answer from what its policy refuses fails
# the run.
#
# Needs REGISTRY, CLUSTER, REGION and kubectl pointed at the cluster. Appends
# to $E2E_RESULTS (JSON) when set, and writes every pod's log as one JSON
# file, $FIRST_INSTANT_DIR/<mode>.json, when that is set: the run's artifact
# holds JSON and nothing else (ADR 25). Runs with busybox alone, so the
# boundary's own run has it too.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
MODE="${1:-}"
case "$MODE" in standard | strict) ;; *) echo "usage: aws-first-instant.sh <standard|strict>" >&2; exit 2 ;; esac
: "${REGISTRY:?}" "${CLUSTER:?}" "${REGION:?}"
FRESH="${FIRST_INSTANT_PODS:-8}"
SAME="${FIRST_INSTANT_SAME:-3}"
OUT="$ROOT/.cache/airgap/first-instant/$MODE"
rm -rf "$OUT"; mkdir -p "$OUT"
digest="$(grep -E '^docker.io/library/busybox:' "$ROOT/airgap/images.txt" | sed 's/.*@//')"
BUSYBOX="$REGISTRY/$CLUSTER/docker.io/library/busybox@$digest"
NS=first-instant OPEN=first-instant-open CANARY_NS=first-instant-canary
# Pods of the two modes never share a name up to the last hyphen.
case "$MODE" in standard) tag=std ;; strict) tag=str ;; esac
results=(); measured=(); failed=0
pass() { results+=("PASS  $1"); printf '  PASS  %s\n' "$1"; }
fail() { results+=("FAIL  $1"); printf '  FAIL  %s\n' "$1"; failed=1; }
measure() { measured+=("$1"); printf '  MEASURED  %s\n' "$1"; }
step() { printf '\n== %s\n' "$*"; }
finish() {
  if [ -n "${FIRST_INSTANT_DIR:-}" ]; then
    mkdir -p "$FIRST_INSTANT_DIR"
    python3 "$ROOT/tests/e2e/first_instant.py" keep "$MODE" "$OUT" "$FIRST_INSTANT_DIR/$MODE.json"
  fi
  if [ "$failed" = 1 ]; then
    # Left as they are, and listed, for whoever reads a run that stopped
    # here: the cluster is destroyed with the run.
    printf '\n== the pods of this check, left as they are\n'
    for ns in "$CANARY_NS" "$NS" "$OPEN"; do kubectl -n "$ns" get pods -o wide 2>&1 | sed 's/^/  /'; done
    kubectl -n "$NS" get events --sort-by=.lastTimestamp 2>&1 | tail -n 15 | sed 's/^/  /'
  else
    kubectl delete namespace "$NS" "$OPEN" --wait=false >/dev/null 2>&1
    [ "$MODE" = strict ] && kubectl delete namespace "$CANARY_NS" --wait=false >/dev/null 2>&1
  fi
  printf '\n'; printf '%s\n' "${results[@]}"; [ "${#measured[@]}" -eq 0 ] || printf 'MEASURED  %s\n' "${measured[@]}"
  if [ -n "${E2E_RESULTS:-}" ]; then
    { printf '%s\n' "${results[@]}"; printf '\n--measured--\n'; [ "${#measured[@]}" -eq 0 ] || printf '%s\n' "${measured[@]}"; } | python3 -c '
import json, os, sys
out = sys.argv[1]
lines = sys.stdin.read().split("\n--measured--\n")
d = json.load(open(out)) if os.path.exists(out) else {"checks": [], "measured": []}
d["checks"] += [{"name": l[6:].strip(), "passed": l.startswith("PASS")} for l in lines[0].splitlines() if l.strip()]
d.setdefault("measured", []).extend(l for l in (lines[1] if len(lines) > 1 else "").splitlines() if l.strip())
json.dump(d, open(out, "w"), indent=1)' "$E2E_RESULTS"
  fi
  exit "$failed"
}

step "a pod's first instant, the network plugin in $MODE mode"
got="$(kubectl -n kube-system get daemonset aws-node -o jsonpath='{.spec.template.spec.containers[?(@.name=="aws-node")].env[?(@.name=="NETWORK_POLICY_ENFORCING_MODE")].value}' 2>/dev/null)"
if [ "$got" = "$MODE" ]; then pass "control: the network plugin on the nodes is set to $MODE (NETWORK_POLICY_ENFORCING_MODE on aws-node)"
else fail "control: the network plugin on the nodes is set to '${got:-nothing}', not $MODE, so nothing below is a measure of $MODE"; finish; fi

# The other mode's namespaces may still be going: a namespace that is being
# deleted takes nothing new.
for ns in "$NS" "$OPEN"; do
  for _ in $(seq 1 90); do
    [ "$(kubectl get namespace "$ns" -o jsonpath='{.status.phase}' 2>/dev/null)" = Terminating ] || break
    sleep 2
  done
done
kubectl apply -f - >/dev/null <<EOF || { fail "control: the namespaces and their policies were not made, so nothing below says anything"; finish; }
apiVersion: v1
kind: Namespace
metadata: {name: $CANARY_NS}
---
apiVersion: v1
kind: Namespace
metadata: {name: $NS}
---
apiVersion: v1
kind: Namespace
metadata: {name: $OPEN}
---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: {name: default-deny, namespace: $NS}
spec:
  podSelector: {}
  policyTypes: [Ingress, Egress]
---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: {name: to-the-canary, namespace: $NS}
spec:
  podSelector: {}
  policyTypes: [Egress]
  egress:
    - to:
        - namespaceSelector:
            matchLabels: {kubernetes.io/metadata.name: $CANARY_NS}
          podSelector:
            matchLabels: {app: canary}
      ports:
        - {protocol: TCP, port: 8080}
EOF

# pod <name> <namespace> <label> <node or ""> <command...>: one busybox pod.
pod() {
  local name="$1" ns="$2" label="$3" node="$4"; shift 4
  python3 -c '
import json, sys
name, ns, label, node, image = sys.argv[1:6]
spec = {
    "restartPolicy": "Never", "terminationGracePeriodSeconds": 1,
    "automountServiceAccountToken": False, "enableServiceLinks": False,
    "securityContext": {"runAsNonRoot": True, "runAsUser": 65532, "seccompProfile": {"type": "RuntimeDefault"}},
    "containers": [{
        "name": "c", "image": image, "command": sys.argv[6:],
        "resources": {"requests": {"cpu": "50m", "memory": "16Mi"}, "limits": {"memory": "256Mi"}},
        "securityContext": {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True, "capabilities": {"drop": ["ALL"]}}}],
}
if node:
    spec["nodeSelector"] = {"kubernetes.io/hostname": node}
print(json.dumps({"apiVersion": "v1", "kind": "Pod",
                  "metadata": {"name": name, "namespace": ns, "labels": {"app": label}}, "spec": spec}))' \
    "$name" "$ns" "$label" "$node" "$BUSYBOX" "$@" | kubectl apply -f - >/dev/null
}

# The canary is made once, in standard, and is there for strict: a pod with
# no policy made in strict would itself be closed.
if ! kubectl -n "$CANARY_NS" get pod canary >/dev/null 2>&1; then
  if [ "$MODE" = strict ]; then
    fail "control: the canary that standard makes is not there, and one made in strict would itself be closed, so nothing below says anything"; finish
  fi
  pod canary "$CANARY_NS" canary "" httpd -f -p 8080 -h /tmp
fi
if ! kubectl -n "$CANARY_NS" wait pod/canary --for=condition=Ready --timeout=180s >/dev/null; then
  fail "control: the canary did not start, so nothing below says anything"; finish
fi
NODE="$(kubectl -n "$CANARY_NS" get pod canary -o jsonpath='{.spec.nodeName}')"
HOST="$(kubectl get node "$NODE" -o jsonpath='{.metadata.labels.kubernetes\.io/hostname}')"
canary_ip="$(kubectl -n "$CANARY_NS" get pod canary -o jsonpath='{.status.podIP}')"
api_ip="$(kubectl -n default get service kubernetes -o jsonpath='{.spec.clusterIP}')"
dns_ip="$(kubectl -n kube-system get pods -l k8s-app=kube-dns --field-selector=status.phase=Running -o jsonpath='{.items[0].status.podIP}')"
# A target with no address would be asked at once and without end: said here,
# not after every pod has spun on it.
if [ -z "$HOST" ] || [ -z "$canary_ip" ] || [ -z "$api_ip" ] || [ -z "$dns_ip" ]; then
  fail "control: no address for the canary's node ('$HOST'), the canary ('$canary_ip'), the API server ('$api_ip') or a running CoreDNS pod ('$dns_ip'), so nothing can be asked"; finish
fi
endpoint_ip="$(timeout 60 kubectl -n "$CANARY_NS" exec canary -- nslookup "api.ecr.$REGION.amazonaws.com" 2>/dev/null | sed -n 's/^Address: *//p' | grep -v ':53$' | head -1)"
TARGETS="api=$api_ip:443 dns=$dns_ip:9153 endpoint=${endpoint_ip:-none}:443 canary=$canary_ip:8080"
printf '  on node %s: %s\n' "$NODE" "$TARGETS"
printf '%s\n' "$TARGETS" >"$OUT/targets.txt"

# What every probing pod runs: one loop a question, all started at once, each
# try stamped with the node's uptime before it is made (hundredths of a
# second). A try is a plain HTTP request: the API server and the endpoint
# answer one on their TLS port with a refusal, CoreDNS's metrics and the
# canary with a page, and any first line back is an answer. A dropped
# connection is cut off at one second, and every try is followed by a
# twentieth of a second's rest: busybox's timeout leaves a process behind
# for about a second after each try, and without the rest four loops of
# answered tries would hold hundreds of them against the pod's memory. The
# rest is the grain of every time below.
# shellcheck disable=SC2016
PROBE='
read start _ </proc/uptime
echo "start $start"
end=$(( ${start%.*} + ${SECONDS_TO_ASK:-7} ))
ask() {
  name="$1" host="${2%:*}" port="${2#*:}"
  while read now _ </proc/uptime && [ "${now%.*}" -lt "$end" ]; do
    if printf "HEAD / HTTP/1.0\r\nHost: %s\r\n\r\n" "$host" | timeout 2 nc -w 1 "$host" "$port" 2>/dev/null | head -c 5 | grep -q .; then
      echo "$name $now answered"
    else
      echo "$name $now nothing"
    fi
    sleep 0.05
  done
}
for t in "$@"; do
  case "$t" in *=none:*) continue ;; esac
  ask "${t%%=*}" "${t#*=}" &
done
wait
echo "done"'

# Which targets answer at all, asked from the canary, which no policy selects
# and which was made before any change of mode. For two seconds: the asking
# ends with a whole second of the clock, and one second could be over before
# a loop had made its first try.
# shellcheck disable=SC2086
timeout 60 kubectl -n "$CANARY_NS" exec canary -- env SECONDS_TO_ASK=2 sh -c "$PROBE" sh $TARGETS >"$OUT/up.log" 2>/dev/null

# run_probe <name> <namespace> [hold]: a pod that asks from its first instant;
# its log is kept. With hold it stays up afterwards, for a pod named like it.
run_probe() {
  local name="$1" ns="$2" hold="${3:-}" script="$PROBE" phase=""
  [ -z "$hold" ] || script="$PROBE; sleep 600"
  # shellcheck disable=SC2086  # one argument a target
  if ! pod "$name" "$ns" probe "$HOST" sh -c "$script" sh $TARGETS; then
    # A pod the cluster did not take: its log is left empty, and the reading
    # of the logs fails on a pod that reported nothing. No minute and a half
    # of waiting for it first.
    printf '  the pod %s was not made\n' "$name"; : >"$OUT/$name.log"; return 0
  fi
  for _ in $(seq 1 90); do
    phase="$(kubectl -n "$ns" get pod "$name" -o jsonpath='{.status.phase}' 2>/dev/null)"
    case "$phase" in Succeeded | Failed) break ;; esac
    [ -n "$hold" ] && kubectl -n "$ns" logs "$name" 2>/dev/null | grep -qx 'done' && break
    sleep 1
  done
  kubectl -n "$ns" logs "$name" >"$OUT/$name.log" 2>/dev/null
  [ -n "$hold" ] || kubectl -n "$ns" delete pod "$name" --wait=true --timeout=60s >/dev/null 2>&1
}

step "the policy handled: a settled pod is refused before any new pod is judged"
pod "$tag-settled" "$NS" probe "$HOST" sleep 600
kubectl -n "$NS" wait "pod/$tag-settled" --for=condition=Ready --timeout=180s >/dev/null
settled=""
for i in $(seq 1 45); do
  # shellcheck disable=SC2086
  timeout 60 kubectl -n "$NS" exec "$tag-settled" -- env SECONDS_TO_ASK=2 sh -c "$PROBE" sh $TARGETS >"$OUT/settled.log" 2>/dev/null
  if python3 "$ROOT/tests/e2e/first_instant.py" settled "$OUT/settled.log"; then settled="$i"; break; fi
  sleep 2
done
kubectl -n "$NS" delete pod "$tag-settled" --wait=true --timeout=60s >/dev/null 2>&1
if [ -n "$settled" ]; then pass "control: a settled pod behind the policies reaches the canary and nothing else, after $settled tries"
else fail "control: a settled pod behind the policies was never refused the API server and CoreDNS while reaching the canary, so no new pod can be judged: $(sort "$OUT/settled.log" | cut -d' ' -f1,3 | uniq -c | tr -s ' ' | paste -sd ';' -)"; finish; fi

step "a pod with no policy at all"
run_probe "$tag-open" "$OPEN"

step "$FRESH pods new to the node, one after another"
for i in $(seq 1 "$FRESH"); do run_probe "$tag$i-first" "$NS"; done

step "$SAME pods named like one still running"
run_probe "$tag-same-0" "$NS" hold
for i in $(seq 1 "$SAME"); do run_probe "$tag-same-$i" "$NS"; done
kubectl -n "$NS" delete pod "$tag-same-0" --wait=false >/dev/null 2>&1

# A reading that stopped, or that judged nothing, is a failure of its own:
# the lines above it would otherwise end the step green with no verdict.
summary="$(python3 "$ROOT/tests/e2e/first_instant.py" summarize "$MODE" "$OUT" "$tag")" \
  || fail "the reading of the pods' logs stopped before its end, so nothing it did not say was judged"
judged=0
while IFS=$'\t' read -r kind text; do
  case "$kind" in
    PASS) pass "$text"; judged=1 ;;
    FAIL) fail "$text"; judged=1 ;;
    MEASURED) measure "$text" ;;
  esac
done <<<"$summary"
[ "$judged" = 1 ] || fail "the reading of the pods' logs judged nothing"
finish
