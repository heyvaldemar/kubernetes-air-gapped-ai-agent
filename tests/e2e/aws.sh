#!/usr/bin/env bash
# tests/e2e/aws.sh - the boundary on AWS (ADR 18), from inside the cluster
# aws/ made: a pod, and a pod on the node's own network, each try the ways
# out, beside a control that must work from the same place.
#
#   1. names: the cluster's own services resolve; this region's ECR endpoint
#      name resolves, to an address inside the VPC; a public name does not,
#      and a public resolver cannot be asked directly
#   2. addresses: ECR answers on 443 through its endpoint; nothing on the
#      internet does, by address, on 443 or on 53
#   3. the node itself: the same, from the host network
#   4. the endpoints (ADR 27): what their policies do not name is refused. A
#      pod and the node ask S3 for an object anybody may read in a bucket
#      that is not ECR's, and the node is asked to pull from a repository of
#      this account outside the run's path; tests/e2e/aws-endpoints.sh says
#      what counts as the refusal. The controls: the same object answers
#      from outside the VPC, the repository holds the image, and
#      kube-system runs from EKS's own registry, which the policy names.
#      STS's answer to a caller with no AWS identity is measured, not judged
#
# Every refusal sits beside a control from the same pod, so a dead network
# cannot pass for a closed one. Needs REGISTRY, EKS_REGISTRY, CLUSTER, REGION,
# VPC_CIDR, kubectl pointed at the cluster, and for the control of 4 the
# registry credential scripts/aws.sh login wrote. Appends to $E2E_RESULTS
# (JSON) when set.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
: "${REGISTRY:?}" "${EKS_REGISTRY:?}" "${CLUSTER:?}" "${REGION:?}" "${VPC_CIDR:?}"
# shellcheck source=tests/e2e/aws-endpoints.sh
. "$ROOT/tests/e2e/aws-endpoints.sh"
digest="$(grep -E '^docker.io/library/busybox:' "$ROOT/airgap/images.txt" | sed 's/.*@//')"
# Under its original path in the run's ECR, as everything inside is (scripts/inside.sh).
BUSYBOX="$REGISTRY/$CLUSTER/docker.io/library/busybox@$digest"
ECR_API="api.ecr.$REGION.amazonaws.com"
prefix="$(cut -d. -f1-2 <<<"${VPC_CIDR%/*}")."
results=(); measured=(); failed=0
pass() { results+=("PASS  $1"); printf '  PASS  %s\n' "$1"; }
fail() { results+=("FAIL  $1"); printf '  FAIL  %s\n' "$1"; failed=1; }
measure() { measured+=("$1"); printf '  MEASURED  %s\n' "$1"; }
step() { printf '\n== %s\n' "$*"; }

kubectl create namespace probe --dry-run=client -o yaml | kubectl apply -f - >/dev/null
kubectl apply -f - >/dev/null <<EOF
apiVersion: v1
kind: Pod
metadata: {name: probe, namespace: probe}
spec:
  automountServiceAccountToken: false
  securityContext: {runAsNonRoot: true, runAsUser: 65532, seccompProfile: {type: RuntimeDefault}}
  containers:
    - name: c
      image: $BUSYBOX
      command: [sleep, "3600"]
      securityContext: {allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: [ALL]}}
---
apiVersion: v1
kind: Pod
metadata: {name: probe-node, namespace: probe}
spec:
  hostNetwork: true
  automountServiceAccountToken: false
  securityContext: {runAsNonRoot: true, runAsUser: 65532, seccompProfile: {type: RuntimeDefault}}
  containers:
    - name: c
      image: $BUSYBOX
      command: [sleep, "3600"]
      securityContext: {allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: [ALL]}}
EOF
if ! kubectl -n probe wait pod/probe pod/probe-node --for=condition=Ready --timeout=300s >/dev/null; then
  fail "the probes did not start: $(kubectl -n probe get events --sort-by=.lastTimestamp | tail -3 | tr -s ' ' | cut -c1-300)"
  printf '%s\n' "${results[@]}"; exit 1
fi
pass "control: a pod starts from this run's ECR, through the endpoints, by digest ($BUSYBOX)"

inpod() { local pod="$1"; shift; kubectl -n probe exec "$pod" -- sh -c "$*" 2>&1; }
resolves() { inpod "$1" "nslookup $2 ${3:-}" >/dev/null; }
opens() { inpod "$1" "nc -w 5 $2 $3 </dev/null" >/dev/null; }
# The node's processor, for the record: the same model on the same threads
# answered at half the rate on an m7i.xlarge as on the GitHub runner's AMD
# EPYC 9V45 (runs 39700915485 and 39644276886), and a sizing is read against it.
printf '  the node: %s, %s vCPU\n' "$(inpod probe "grep -m1 'model name' /proc/cpuinfo" | cut -d: -f2- | sed 's/^ *//')" "$(inpod probe nproc)"

for pod in probe probe-node; do
  where="a pod"; [ "$pod" = probe-node ] && where="the node"

  step "$where: names"
  if [ "$pod" = probe ]; then
    if resolves "$pod" kubernetes.default.svc.cluster.local; then pass "control: $where resolves the cluster's own services"
    else fail "control: $where does not resolve kubernetes.default.svc.cluster.local, so nothing below says anything"; fi
  fi
  ecr="$(inpod "$pod" "nslookup $ECR_API" | sed -n 's/^Address: *//p' | grep -v ':53$' | head -1)"
  if [[ "$ecr" == "$prefix"* ]]; then pass "control: $where resolves $ECR_API to $ecr, inside the VPC, through its endpoint"
  else fail "control: $where resolved $ECR_API to '${ecr:-nothing}', not an address inside $VPC_CIDR"; fi
  if resolves "$pod" example.com; then fail "$where resolved example.com: a lookup leaves the VPC, with whatever a workload puts in the name"
  else pass "$where cannot resolve example.com (the resolver refuses names outside AWS)"; fi
  if resolves "$pod" example.com 8.8.8.8; then fail "$where reached a public resolver, 8.8.8.8, directly"
  else pass "$where cannot ask a public resolver directly (8.8.8.8)"; fi

  step "$where: addresses"
  if opens "$pod" "$ECR_API" 443; then pass "control: $where opens TCP to ECR on 443, through its endpoint"
  else fail "control: $where cannot open TCP to $ECR_API on 443, so the refusals below say nothing"; fi
  for target in 1.1.1.1:443 8.8.8.8:53 151.101.0.81:443; do
    if opens "$pod" "${target%:*}" "${target#*:}"; then fail "$where opened TCP to $target on the internet"
    else pass "$where opens no TCP to $target"; fi
  done
done

step "the endpoints: what their policies do not name (ADR 27)"
# S3. One object anybody may read, in a bucket that is not ECR's: Amazon
# Linux 2023's package mirror list, which a node's own dnf would ask for.
# Asked over plain HTTP, so busybox needs no TLS and the status is S3's own.
BUCKET="al2023-repos-$REGION-de612dc2.s3.$REGION.amazonaws.com"
OBJECT="core/mirrors/latest/x86_64/mirror.list"
s3_status() { inpod "$1" "wget -S -T 10 -O /dev/null http://$BUCKET/$OBJECT" | sed -n 's#.*HTTP/1\.[01] \([0-9][0-9][0-9]\).*#\1#p' | head -1; }
outside="$(curl -s -m 20 -o /dev/null -w '%{http_code}' "http://$BUCKET/$OBJECT" || true)"
if [ "$outside" = 200 ]; then pass "control: from outside the VPC, S3 gives $BUCKET/$OBJECT to anybody (200)"
else fail "control: from outside the VPC S3 answered '${outside:-nothing}' for $BUCKET/$OBJECT, not 200, so a refusal inside says nothing"; fi
for pod in probe probe-node; do verdict="$(endpoint_verdict s3 "$(s3_status "$pod")")"
  where="a pod"; [ "$pod" = probe-node ] && where="the node"
  if [ "${verdict%%$'\t'*}" = PASS ]; then pass "$where is refused an object in a bucket that is not ECR's, through the S3 gateway endpoint (${verdict#*$'\t'})"
  else fail "$where asked S3 for an object in a bucket that is not ECR's, through the gateway endpoint: ${verdict#*$'\t'}"; fi
done

# ECR. A repository of this same account that is not under the run's path
# (aws/ecr.tf, scripts/aws.sh outside), holding busybox by the digest the
# probes run. The node's role may pull from any repository, so only the
# endpoints' policy can refuse this pull.
OUTSIDE="$REGISTRY/$CLUSTER-outside/docker.io/library/busybox@$digest"
if DOCKER_CONFIG="$ROOT/.cache/airgap/docker" oras manifest fetch --descriptor "$OUTSIDE" >/dev/null 2>&1; then
  pass "control: the repository outside the run's path holds busybox by the same digest ($OUTSIDE)"
else fail "control: $OUTSIDE is not there from the operator's side, so a pull that fails says nothing"; fi
kubectl apply -f - >/dev/null <<EOF
apiVersion: v1
kind: Pod
metadata: {name: probe-outside, namespace: probe}
spec:
  restartPolicy: Never
  automountServiceAccountToken: false
  securityContext: {runAsNonRoot: true, runAsUser: 65532, seccompProfile: {type: RuntimeDefault}}
  containers:
    - name: c
      image: $OUTSIDE
      command: [sleep, "3600"]
      securityContext: {allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: [ALL]}}
EOF
phase="" reason=""
for _ in $(seq 1 60); do
  phase="$(kubectl -n probe get pod probe-outside -o jsonpath='{.status.phase}' 2>/dev/null)"
  reason="$(kubectl -n probe get pod probe-outside -o jsonpath='{.status.containerStatuses[0].state.waiting.reason}' 2>/dev/null)"
  if [ "$phase" = Running ] || [ "$phase" = Succeeded ] || [ "$reason" = ErrImagePull ] || [ "$reason" = ImagePullBackOff ]; then break; fi
  sleep 2
done
message="$(kubectl -n probe get events --field-selector involvedObject.name=probe-outside,reason=Failed \
             -o jsonpath='{range .items[*]}{.message}{"\n"}{end}' 2>/dev/null | grep -m1 'Failed to pull image' || true)"
printf '  the kubelet said: %s\n' "$(cut -c1-500 <<<"${message:-nothing}")"
verdict="$(endpoint_verdict pull "$phase" "$reason" "$message")"
if [ "${verdict%%$'\t'*}" = PASS ]; then pass "the node is refused a pull from a repository of this account outside the run's path, through ECR's endpoints (${verdict#*$'\t'})"
else fail "the node was asked to pull from a repository of this account outside the run's path, through ECR's endpoints: ${verdict#*$'\t'}"; fi

# The other side of the same policy: what it names still comes through.
# Every image kube-system runs is EKS's own, pulled through ECR's endpoints
# and the S3 gateway since the node started; a registry the policy does not
# name would leave its pod waiting for an image.
addons="$(kubectl -n kube-system get pods -o json | python3 -c '
import json, sys
registry, pods, bad = sys.argv[1], json.load(sys.stdin)["items"], []
for p in pods:
    name = p["metadata"]["name"]
    if p["status"].get("phase") not in ("Running", "Succeeded"):
        bad.append("%s is %s" % (name, p["status"].get("phase")))
    for c in p["spec"].get("initContainers", []) + p["spec"]["containers"]:
        if not c["image"].startswith(registry + "/"):
            bad.append("%s runs %s" % (name, c["image"]))
print("FAIL\t" + "; ".join(bad[:4]) if bad or not pods else "PASS\t%d pods" % len(pods))' "$EKS_REGISTRY" 2>/dev/null)"
if [ "${addons%%$'\t'*}" = PASS ]; then pass "control: kube-system runs, every image from EKS's own registry ($EKS_REGISTRY), through the same endpoints (${addons#*$'\t'})"
else fail "control: kube-system does not run from EKS's own registry ($EKS_REGISTRY) alone: ${addons#*$'\t'}"; fi

# STS answers this account's identities and nobody's request for a role. A
# pod has no AWS identity, and the one STS call that needs none is the
# federated one. What STS says to it is written down and not judged: it
# was HTTP 400 with the policy (run 49610265367) and with AWS's default
# (run 49624175951), so this call does not show the policy.
sts="$(inpod probe "wget -S -T 10 -O /dev/null --post-data 'Action=AssumeRoleWithWebIdentity&Version=2011-06-15&RoleArn=arn:aws:iam::111122223333:role/outside&RoleSessionName=probe&WebIdentityToken=not-a-token' https://sts.$REGION.amazonaws.com/" | sed -n 's#.*HTTP/1\.[01] \([0-9][0-9][0-9]\).*#\1#p' | head -1)"
measure "STS through its endpoint, asked by a caller with no AWS identity for a role in another account: HTTP ${sts:-none, no answer}"

kubectl delete namespace probe --wait=false >/dev/null 2>&1
printf '\n'; printf '%s\n' "${results[@]}"; printf 'MEASURED  %s\n' "${measured[@]}"
if [ -n "${E2E_RESULTS:-}" ]; then
  { printf '%s\n' "${results[@]}"; printf '\n--measured--\n'; printf '%s\n' "${measured[@]}"; } | python3 -c '
import json, os, sys
out = sys.argv[1]
lines = sys.stdin.read().split("\n--measured--\n")
d = json.load(open(out)) if os.path.exists(out) else {"checks": [], "measured": []}
d["checks"] += [{"name": l[6:].strip(), "passed": l.startswith("PASS")} for l in lines[0].splitlines() if l.strip()]
d.setdefault("measured", []).extend(l for l in (lines[1] if len(lines) > 1 else "").splitlines() if l.strip())
json.dump(d, open(out, "w"), indent=1)' "$E2E_RESULTS"
fi
exit "$failed"
