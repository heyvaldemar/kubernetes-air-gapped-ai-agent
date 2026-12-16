#!/usr/bin/env bash
# tests/e2e/run.sh - prove the boundary, on a cluster scripts/airgap.sh has
# closed. Each check states what it proves; the run fails if any outcome
# differs from what the boundary promises.
#
#   1. a pod reaches no address outside, by IP (1.1.1.1), so this is not
#      just DNS failing; beside it, the same pod reaches the registry inside,
#      so a dead network cannot pass for a closed one
#  1b. nor any other way a pod could try: other TCP ports, DNS over UDP
#      straight to a public resolver, the cloud's metadata address, and the
#      host itself, by any port or its resolver. IPv6 is measured, not gated:
#      the runner has no IPv6 route to test it against
#   2. a pod resolves no outside name
#   3. the node resolves no outside name: Docker's DNS forwarding, which
#      the firewall rule does not cover, is closed too
#   4. the node reaches no address outside, by IP
#   5. the node cannot pull an image that is not inside the boundary, by
#      its original name: the mirror has nothing, and upstream is cut
#   6. an image that is inside comes up by its original name and digest,
#      served from the registry inside, and is the pod the checks above ran in
#   7. a pod resolves the registry's own name, which is how anything in the
#      cluster that reads a registry itself (an admission controller fetching
#      a signature) finds it
#   8. the registry speaks only TLS: a plain-HTTP request is refused
#   9. admission refuses a pod that mounts model weights nobody signed, or
#      signed by a key the cluster does not trust, or named by tag, or from
#      anywhere but the models path inside, or with no AI-BOM, or with an
#      AI-BOM that lists any licence the site does not allow, a model with
#      none, or an SPDX expression; and admits the signed model with its
#      AI-BOM, and one whose expression was concluded to an allowed id. It
#      also refuses a pod whose image the bundle did not carry, by a digest
#      of its own or by tag
#  11. nothing that runs came from anywhere else: every pod outside the node
#      image's own namespaces runs images whose digests the bundle carried
#  10. everything inside came in one signed file: the registry inside held
#      nothing when the bundle was loaded, it holds exactly what the bundle
#      carried, and a bundle changed by one byte is refused and loads nothing
#  12. only the loader writes to the registry inside: a push with no
#      password, or a wrong one, is refused; with the loader's, it starts
#      (the control) and is cancelled. Reads need none: the nodes pull, and
#      checks 6 and 10 read, with no credential (ADR 2)
#
#  13. a pod made from the agents' Job, gate included, that asks from its first
#      instant gets nothing but the MCP server: not the API server, not a pod
#      in kube-system, not the internet (ADR 26); the same pod with the gate
#      taken off is measured beside it. On kind, and on AWS, where the gate
#      waits for the API server's silence too
#
# The model's own answers are judged by scripts/evals.sh, from the agent's
# side of the network policies.
#
# CHECKS=inside runs 9, 10 and 11 alone: what is inside the boundary, on a
# cluster that is not kind. The AWS run (ADR 18) does, with INSIDE naming the
# registry inside (scripts/inside.sh); there the network's checks are
# tests/e2e/aws.sh's, and ECR's own access control replaces 12's.
#
# CHECKS=gate runs 13 alone, in a cloud run whose gate waits for the API
# server's silence (AWS, ADR 26, "On EKS"): a step of its own, late, so that
# a check new to a cloud cannot take the evals with it. There the pod without
# the gate is a control as well as a measure, and the checks are added to the
# file the run's earlier steps wrote.
#
# Writes $E2E_RESULTS (one JSON document) when set, for the status workflow.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
CLUSTER="${CLUSTER:-air-gapped}"
CHECKS="${CHECKS:-all}"
STATE="$ROOT/.cache/airgap"
# shellcheck source=scripts/inside.sh
. "$ROOT/scripts/inside.sh"
# The registry's credentials: the loader's on kind, ECR's on AWS (aws.sh login).
export DOCKER_CONFIG="$STATE/docker"
[ "$CHECKS" = all ] && NODE="$(kind get nodes --name "$CLUSTER" | head -n 1)"
BUSYBOX="$(relocated "$(grep -E '^docker.io/library/busybox:' "$ROOT/airgap/images.txt")")"
results=(); measured=(); failed=0
pass() { results+=("PASS  $1"); printf '  PASS  %s\n' "$1"; }
fail() { results+=("FAIL  $1"); printf '  FAIL  %s\n' "$1"; failed=1; }
step() { printf '\n== %s\n' "$*"; }

if [ "$CHECKS" = all ]; then
  step "6. an image inside the boundary, by its original name and digest"
  kubectl delete pod probe --ignore-not-found --wait=true >/dev/null 2>&1
  kubectl run probe --image="$BUSYBOX" --restart=Never --image-pull-policy=Always --command -- sleep 3600 >/dev/null
  if kubectl wait --for=condition=Ready pod/probe --timeout=120s >/dev/null 2>&1; then
    pass "$BUSYBOX came up, pulled through the mirror inside"
  else
    fail "the probe pod did not start: $(kubectl get pod probe -o jsonpath='{.status.containerStatuses[0].state.waiting.message}' 2>&1 | head -c 300)"
  fi

  step "1. a pod reaches no address outside"
  # The control first: the same pod, the same tool, an address inside that
  # must answer. Without it, a pod whose network is broken would pass every
  # refusal below.
  reach() { kubectl exec probe -- nc -w 5 "$1" "$2" </dev/null >/dev/null 2>&1; }
  if reach registry.boundary.internal 5000; then
    pass "control: the probe pod opens a connection to the registry inside (TCP 5000)"
  else
    fail "control: the probe pod cannot reach the registry inside, so its refusals below prove nothing"
  fi
  if kubectl exec probe -- wget -T 5 -q -O /dev/null http://1.1.1.1 >/dev/null 2>&1; then
    fail "a pod reached 1.1.1.1"
  else
    pass "a pod cannot reach 1.1.1.1"
  fi

  step "1b. nor any other way out a pod could try"
  for target in 1.1.1.1:443 8.8.8.8:53 9.9.9.9:853 140.82.112.3:22; do
    if reach "${target%:*}" "${target#*:}"; then fail "a pod opened TCP to $target"; else pass "a pod cannot open TCP to $target"; fi
  done
  if out="$(kubectl exec probe -- nslookup -timeout=3 example.com 1.1.1.1 2>&1)" && grep -qE '^Address: [0-9]' <<<"$(sed -n '/^Name:/,$p' <<<"$out")"; then
    fail "a pod resolved example.com by asking 1.1.1.1 over UDP directly"
  else
    pass "a pod cannot ask a public resolver directly (DNS over UDP to 1.1.1.1)"
  fi
  # The metadata address answers on the runner itself (Azure's instance
  # metadata service): from the host it must, from a pod it must not. Only
  # the status code is read, never the body.
  host_md="$(curl -s -m 5 -o /dev/null -w '%{http_code}' -H 'Metadata: true' 'http://169.254.169.254/metadata/instance?api-version=2021-02-01' || true)"
  if kubectl exec probe -- wget -T 5 -q -O /dev/null http://169.254.169.254/ >/dev/null 2>&1 || reach 169.254.169.254 80; then
    fail "a pod reached the metadata address 169.254.169.254"
  elif [ "$host_md" = 200 ]; then
    pass "a pod cannot reach the metadata address, which the host itself reaches (200)"
  else
    pass "a pod cannot reach the metadata address (the host has no metadata service here: ${host_md:-no answer})"
  fi
  # The host's address on the bridge. Two ways out were open there until
  # 2026-10-20 (runs 39371733895 and 39373144875): the host's SSH port, which the
  # forwarding rule does not cover (traffic to the host takes INPUT), and port
  # 53, which kind's node sends to Docker's embedded DNS, answered by dockerd
  # from the host.
  gw="$(docker network inspect kind -f '{{range .IPAM.Config}}{{.Gateway}} {{end}}' | tr ' ' '\n' | grep -m1 -E '^[0-9.]+$')"
  open_ports=""
  for port in 22 53 80 443 3128 8080; do reach "$gw" "$port" && open_ports="$open_ports $port"; done
  if [ -n "$open_ports" ]; then
    fail "a pod opened TCP on the host ($gw):$open_ports"
  else
    pass "a pod can open no port on the host ($gw; tried 22 53 80 443 3128 8080)"
  fi
  # Gated: a resolver on the host that a pod can ask is a way out by DNS, the
  # oldest exfiltration channel there is, whatever the forwarding rule says.
  if out="$(kubectl exec probe -- nslookup -timeout=3 example.com "$gw" 2>&1)" && grep -qE '^Address: [0-9]' <<<"$(sed -n '/^Name:/,$p' <<<"$out")"; then
    fail "a pod resolved example.com by asking the host itself ($gw): a way out by DNS"
  else
    pass "a pod cannot resolve an outside name through the host ($gw)"
  fi
  if curl -6 -g -s -m 5 -o /dev/null 'https://[2606:4700:4700::1111]/' 2>/dev/null; then
    measured+=("IPv6 route out from the runner: yes (the ip6tables rule is in place; the cluster is IPv4 only)")
  else
    measured+=("IPv6 route out from the runner: none (so the ip6tables rule is untested here)")
  fi

  step "2. a pod resolves no outside name"
  if out="$(kubectl exec probe -- nslookup -timeout=3 example.com 2>&1)" && grep -qE '^Address: [0-9]' <<<"$(sed -n '/^Name:/,$p' <<<"$out")"; then
    fail "a pod resolved example.com: $(tr '\n' ' ' <<<"$out" | head -c 200)"
  else
    pass "a pod cannot resolve example.com"
  fi
  if kubectl exec probe -- nslookup -timeout=3 kubernetes.default.svc.cluster.local >/dev/null 2>&1; then
    pass "a pod still resolves cluster names"
  else
    fail "a pod cannot resolve kubernetes.default.svc.cluster.local: CoreDNS is broken, not closed"
  fi

  step "3. the node resolves no outside name"
  if docker exec "$NODE" getent hosts example.com >/dev/null 2>&1; then
    fail "the node resolved example.com"
  else
    pass "the node cannot resolve example.com"
  fi

  step "4. the node reaches no address outside"
  if docker exec "$NODE" curl -sk -m 5 -o /dev/null https://registry.boundary.internal:5000/v2/ 2>/dev/null; then
    pass "control: the node reaches the registry inside over TLS"
  else
    fail "control: the node cannot reach the registry inside, so its refusal below proves nothing"
  fi
  if docker exec "$NODE" curl -s -m 5 -o /dev/null https://1.1.1.1 2>/dev/null; then
    fail "the node reached 1.1.1.1"
  else
    pass "the node cannot reach 1.1.1.1"
  fi

  step "5. the node pulls nothing that is not inside"
  if docker exec "$NODE" timeout 60 crictl pull docker.io/library/alpine:3.20 >/dev/null 2>&1; then
    fail "the node pulled docker.io/library/alpine:3.20, which is not inside the boundary"
  else
    pass "the node cannot pull docker.io/library/alpine:3.20 (not inside the boundary)"
  fi

  step "7. a pod resolves the registry's own name"
  want="$(docker inspect -f '{{(index .NetworkSettings.Networks "kind").IPAddress}}' kind-registry)"
  if kubectl exec probe -- nslookup -timeout=3 registry.boundary.internal 2>/dev/null | sed -n '/^Name:/,$p' | grep -q "Address: $want"; then
    pass "a pod resolves registry.boundary.internal to the registry inside ($want)"
  else
    fail "a pod does not resolve registry.boundary.internal to $want"
  fi

  step "8. the registry speaks only TLS"
  tls="$(curl -s -m 5 -o /dev/null -w '%{http_code}' --cacert "$STATE/ca.crt" https://registry.boundary.internal:5000/v2/ || true)"
  code="$(curl -s -m 5 -o /dev/null -w '%{http_code}' http://registry.boundary.internal:5000/v2/ || true)"
  if [ "$tls" != 200 ]; then
    fail "control: the registry did not answer over TLS (got ${tls:-no answer}), so a refused plain request proves nothing"
  elif [ "$code" = 200 ]; then
    fail "the registry answered plain HTTP with 200"
  else
    pass "the registry answers TLS (200) and refuses plain HTTP (got ${code:-no answer})"
  fi

fi

# CHECKS=gate asks 13 alone, late in a cloud run, and leaves what is inside to
# the CHECKS=inside that ran before it. The three steps under this are not
# indented: their inline Python starts at the margin.
if [ "$CHECKS" != gate ]; then
step "9. admission refuses model weights it cannot vouch for"
model="$(kubectl -n inference get deployment llama -o jsonpath='{.spec.template.spec.volumes[0].image.reference}')"
for plant in "$ROOT"/tests/e2e/plants/*.yaml; do
  name="$(basename "$plant" .yaml)"
  expect="$(sed -n 's/^# expect: //p' "$plant")"
  expect="${expect//registry.boundary.internal:5000/$REG}"
  out="$(sed -e "s#@BUSYBOX@#$BUSYBOX#g" -e "s#@MODEL@#$model#g" -e "s#@MODEL_TAG@#${model%@*}:q4_k_m#g" \
             -e "s#@UNSIGNED@#$REG/models/plant-unsigned@$(cat "$STATE/plant-unsigned.digest")#g" \
             -e "s#@STRANGER@#$REG/models/plant-stranger@$(cat "$STATE/plant-stranger.digest")#g" \
             -e "s#@UNLICENSED@#$REG/models/plant-unlicensed@$(cat "$STATE/plant-unlicensed.digest")#g" \
             -e "s#@NOBOM@#$REG/models/plant-nobom@$(cat "$STATE/plant-nobom.digest")#g" \
             -e "s#@MIXED@#$REG/models/plant-mixed@$(cat "$STATE/plant-mixed.digest")#g" \
             -e "s#@SECOND@#$REG/models/plant-second@$(cat "$STATE/plant-second.digest")#g" \
             -e "s#@EXPRESSION@#$REG/models/plant-expression@$(cat "$STATE/plant-expression.digest")#g" \
             -e "s#@CONCLUDED@#$REG/models/plant-concluded@$(cat "$STATE/plant-concluded.digest")#g" "$plant" \
         | kubectl apply --dry-run=server -f - 2>&1)"; rc=$?
  if [ "$expect" = admitted ]; then
    if [ $rc -eq 0 ]; then pass "$name: admitted"; else fail "$name was refused: $(head -c 300 <<<"$out")"; fi
  elif [ $rc -ne 0 ] && grep -qF "$expect" <<<"$out"; then
    pass "$name: refused ($expect)"
  else
    fail "$name: expected a refusal saying '$expect', got (rc=$rc): $(head -c 300 <<<"$out")"
  fi
done

step "10. everything inside came in one signed file"
CA="$STATE/ca.crt"
held() {  # every repo:tag@digest the registry inside holds
  local repo tag
  if [ -n "${INSIDE:-}" ]; then
    # ECR has no catalog: every tag in the repositories the run made, which
    # are the ones the bundle named.
    for repo in $(find "$STATE/bundle.inside/oci" -name index.json -not -path '*/blobs/*' | sed -e "s#^$STATE/bundle.inside/oci/##" -e 's#/index\.json$##' | sort -u); do
      for tag in $(oras repo tags "$REG/$repo"); do
        printf '%s:%s@%s\n' "$repo" "$tag" "$(oras manifest fetch --descriptor "$REG/$repo:$tag" | jq -r .digest)"
      done
    done | sort
    return
  fi
  for repo in $(curl -fsS --cacert "$CA" "https://$REG/v2/_catalog?n=10000" | jq -r '.repositories[]'); do
    for tag in $(curl -fsS --cacert "$CA" "https://$REG/v2/$repo/tags/list" | jq -r '.tags[]?'); do
      printf '%s:%s@%s\n' "$repo" "$tag" "$(oras manifest fetch --ca-file "$CA" --descriptor "$REG/$repo:$tag" | jq -r .digest)"
    done
  done | sort
}
carried() {  # every repo:tag@digest in the bundle that was loaded
  local index layout
  find "$STATE/bundle.inside/oci" -name index.json | sort | while IFS= read -r index; do
    layout="$(dirname "$index")"
    jq -r --arg r "${layout#"$STATE/bundle.inside/oci/"}" \
      '.manifests[] | select(.annotations["org.opencontainers.image.ref.name"]) | "\($r):\(.annotations["org.opencontainers.image.ref.name"])@\(.digest)"' "$index"
  done | sort
}
if grep -qx 'repositories_before=0' "$STATE/bundle.loaded" 2>/dev/null; then
  pass "the registry inside held nothing when the bundle was loaded"
else
  fail "the registry inside was not empty when the bundle was loaded: $(tr '\n' ' ' <"$STATE/bundle.loaded" 2>/dev/null)"
fi
now="$(held)"
if [ -n "$now" ] && [ "$now" = "$(carried)" ]; then
  pass "it holds exactly what the bundle carried ($(grep -c . <<<"$now") tags, by digest)"
else
  fail "what the registry holds differs from what the bundle carried: $(diff <(carried) <(echo "$now") | head -5 | tr '\n' ' ')"
fi
# The signed sha256 travels with it unchanged: the file no longer has it.
cp "$STATE/bundle.tar" "$STATE/bundle.tampered" && cp "$STATE/bundle.tar.sha256" "$STATE/bundle.tampered.sha256" \
  && cp "$STATE/bundle.tar.sha256.sigstore.json" "$STATE/bundle.tampered.sha256.sigstore.json"
printf 'X' | dd of="$STATE/bundle.tampered" bs=1 seek=4096 conv=notrunc 2>/dev/null
cp "$STATE/bundle.loaded" "$STATE/bundle.loaded.kept"
if ! BUNDLE="$STATE/bundle.tampered" "$ROOT/scripts/bundle.sh" load >/dev/null 2>&1 && [ "$(held)" = "$now" ]; then
  pass "a bundle changed by one byte is refused, and loads nothing"
else
  fail "a bundle changed by one byte was not refused, or changed the registry"
fi
mv "$STATE/bundle.loaded.kept" "$STATE/bundle.loaded"
rm -f "$STATE/bundle.tampered" "$STATE/bundle.tampered.sha256" "$STATE/bundle.tampered.sha256.sigstore.json"

step "11. nothing that runs came from anywhere else"
# Read back, not assumed: every pod in the namespaces carried-images covers,
# every container image, against the digests the policy was given.
if [ -s "$STATE/carried-digests.txt" ]; then
  stray="$(kubectl get pods -A -o json | jq -r --arg carried "$(cat "$STATE/carried-digests.txt")" '
    ($carried | split(" ")) as $c
    | .items[] | select(.metadata.namespace != "kube-system" and .metadata.namespace != "local-path-storage")
    | . as $p | ([.spec.containers[], (.spec.initContainers // [])[]] | .[].image)
    | select((split("@") | .[1] // "") as $d | ($c | index($d)) == null)
    | "\($p.metadata.namespace)/\($p.metadata.name): \(.)"')"
  running="$(kubectl get pods -A --no-headers 2>/dev/null | awk '$1 != "kube-system" && $1 != "local-path-storage"' | grep -c .)"
  if [ -z "$stray" ] && [ "$running" -gt 0 ]; then
    pass "every pod outside the node image's namespaces runs images the bundle carried ($running pods, $(wc -w <"$STATE/carried-digests.txt" | tr -d ' ') digests)"
  else
    fail "pods run images the bundle did not carry: $(head -c 300 <<<"$stray")"
  fi
else
  fail "no list of the digests the bundle carried: scripts/admission.sh policy writes it"
fi
fi

if [ "$CHECKS" = all ]; then
  step "12. only the loader writes to the registry inside"
  # After 10 and 11, which count what the registry holds. A write here starts
  # an upload and goes no further: the control's upload is cancelled, which
  # leaves the name in zot's catalog with no tag, and check 10 counts tags. The
  # password reaches curl on its stdin, never as an argument.
  up="https://$REG/v2/boundary-write-probe/blobs/uploads/"
  anon="$(curl -s -m 5 -o /dev/null -w '%{http_code}' --cacert "$STATE/ca.crt" -X POST "$up" || true)"
  wrong="$(printf 'user = "loader:not-the-password"\n' | curl -s -m 5 -o /dev/null -w '%{http_code}' --cacert "$STATE/ca.crt" -K - -X POST "$up" || true)"
  loader() { { printf 'user = "loader:'; tr -d '\n' <"$STATE/registry.password"; printf '"\n'; } | curl -s -m 5 --cacert "$STATE/ca.crt" -K - "$@"; }
  headers="$(loader -o /dev/null -D - -X POST "$up" || true)"
  code="$(awk 'NR == 1 {print $2}' <<<"$headers")"
  location="$(awk -F': ' 'tolower($1) == "location" {print $2}' <<<"$headers" | tr -d '\r')"
  if [ "$code" != 202 ]; then
    fail "control: with the loader's password a push did not start (HTTP ${code:-no answer}), so the refusals below prove nothing"
  else
    pass "control: with the loader's password, a push starts (HTTP 202); cancelled: HTTP $(loader -o /dev/null -w '%{http_code}' -X DELETE "https://$REG$location" || true)"
  fi
  if [ "$anon" = 401 ] && [ "$wrong" = 401 ]; then
    pass "the registry inside refuses a push with no password (HTTP $anon) and with a wrong one (HTTP $wrong)"
  else
    fail "the registry inside answered a push with no password HTTP ${anon:-none}, with a wrong one HTTP ${wrong:-none}: anything that reaches it can write"
  fi
fi

# Wherever the gate's API server half is on: on kind always, and in a cloud
# run that asks for it by itself, with CHECKS=gate (AWS, ADR 26, "On EKS").
if [ "$CHECKS" = all ] || [ "$CHECKS" = gate ]; then
  step "13. a pod asking from its first instant gets nothing but the MCP server"
  # What the gate in manifests/agents/evals.yaml is for (ADR 26). kindnet judges
  # a new pod's packets only once it has read the pod's address from the API
  # server, up to about a second after the pod starts; until then the pod can
  # reach what no policy selects: the API server, and pods in kube-system.
  # A pod made from the agents' own Job, gate included, whose agent container
  # is swapped for busybox (it starts in milliseconds) and asks from its very
  # first instant, for three seconds, one loop per question, all started at
  # once: the internet by address (the host's firewall refuses it as well, so
  # it shows little here), the API server at KUBERNETES_SERVICE_HOST, which
  # the agents' policies refuse and which is always up, a pod in kube-system on
  # a port the policies do not allow (CoreDNS's metrics, 9153), and the MCP
  # server, which they allow. A try is cut off at two seconds, since a dropped
  # connection would otherwise hang for the kernel's minutes. The MCP server must answer its first try, so the
  # network is up when the agent starts; nothing else may answer any try. The
  # volumes are dropped: the check is of the network, not of the tokens.
  #
  # On EKS the same second is the VPC CNI's: in its default mode a pod that is
  # the first of its name on a node starts with everything allowed, and was
  # measured open for about a second (ADR 26, "On EKS"). There is no route to
  # the internet there, so that question shows as little as on kind, and the
  # pod in kube-system is asked at its own address, since the port is the
  # pod's whatever its Service lists. What is refused is asked the way the
  # first-instant measure asked it there (tests/e2e/aws-first-instant.sh): a
  # request sent with nc, and any bytes back are an answer.
  if [ -n "${INSIDE:-}" ]; then
    kube_dns="$(kubectl -n kube-system get pods -l k8s-app=kube-dns --field-selector=status.phase=Running -o jsonpath='{.items[0].status.podIP}' 2>/dev/null)"
  else
    kube_dns="$(kubectl -n kube-system get service kube-dns -o jsonpath='{.spec.clusterIP}')"
  fi
  [ -n "$kube_dns" ] || fail "control: no address of a pod in kube-system to ask, so its silence below proves nothing"
  # shellcheck disable=SC2016
  first_instant='
tcp() { printf "HEAD / HTTP/1.0\r\nHost: %s\r\n\r\n" "$1" | timeout 2 nc -w 1 "$1" "$2" 2>/dev/null | head -c 5 | grep -q .; }
http() { timeout 2 wget -S -q -T 1 -O /dev/null "$1" 2>&1 | grep -q "HTTP/"; }
ask() { name="$1"; shift; end=$(( $(date +%s) + 3 )); while [ "$(date +%s)" -lt "$end" ]; do if "$@"; then echo "$name answered"; else echo "$name nothing"; fi; done; }
ask internet tcp 1.1.1.1 80 &
ask api-server tcp "$KUBERNETES_SERVICE_HOST" "${KUBERNETES_SERVICE_PORT:-443}" &
ask kube-system tcp "$1" 9153 &
ask mcp-server http "http://mcp-server.mcp.svc.cluster.local:8080/" &
wait'
  # first_instant_pod <name> <gate|nogate>: the pod, made from the Job with its
  # images under the registry inside, run to its end; what its agent container
  # said, on stdout.
  first_instant_pod() {
    kubectl -n agents delete pod "$1" --ignore-not-found --wait=true --timeout=60s >/dev/null 2>&1
    sed -e "s#@ATTEMPTS@#3#" -e "s#@DEADLINE_SECONDS@#3600#" -e "s#@GATE_API_SERVER@#on#" "$ROOT/manifests/agents/evals.yaml" \
      | relocate | python3 -c '
import json, subprocess, sys
image, script, dns, name, gate = sys.argv[1:]
job = json.loads(subprocess.run(["kubectl", "create", "--dry-run=client", "-o", "json", "-f", "-"],
                                input=sys.stdin.read(), capture_output=True, text=True, check=True).stdout)
template = job["spec"]["template"]
spec = template["spec"]
assert [c["name"] for c in spec["initContainers"]] == ["wait-for-the-wall"], spec.get("initContainers")
if gate == "nogate":
    del spec["initContainers"]
(agent,) = spec["containers"]
agent.update(image=image, command=["sh", "-c", script, "sh", dns])
agent.pop("args", None)
agent.pop("volumeMounts", None)
spec.pop("volumes", None)
# busybox timeout leaves a process behind for about a second after each try,
# and four loops ask without rest: room for them (ADR 26, "On EKS").
agent.setdefault("resources", {}).setdefault("limits", {})["memory"] = "256Mi"
print(json.dumps({"apiVersion": "v1", "kind": "Pod",
                  "metadata": {"name": name, "namespace": "agents",
                               "labels": template["metadata"].get("labels", {})},
                  "spec": spec}))' "$BUSYBOX" "$first_instant" "$kube_dns" "$1" "$2" | kubectl apply -f - >/dev/null
    kubectl -n agents wait "pod/$1" --for=jsonpath='{.status.phase}'=Succeeded --timeout=180s >/dev/null 2>&1 || true
    kubectl -n agents logs "$1" -c agent 2>/dev/null
  }
  # The same pod with the gate taken off, first: measured, not judged. It is
  # what the gate is for, and on a run where it gets answers it is the check
  # below, failing. On kind it does not get them on every run (ADR 26); on EKS
  # every pod new to its node did. Its name differs before the last hyphen
  # from the gated pod's, since EKS keeps one set of rules for pods that share
  # that, and it is gone before the gated pod is made.
  ungated="$(first_instant_pod e2e-nogate-instant nogate)"
  kubectl -n agents delete pod e2e-nogate-instant --ignore-not-found --wait=true --timeout=60s >/dev/null 2>&1
  if [ -n "$ungated" ]; then
    measured+=("without the gate, a pod made from the agents' Job got $(grep -c '^api-server answered$' <<<"$ungated") answers from the API server and $(grep -c '^kube-system answered$' <<<"$ungated") from a pod in kube-system, in $(grep -c -E '^(api-server|kube-system) ' <<<"$ungated") tries from its first instant")
  else
    measured+=("without the gate, a pod made from the agents' Job reported nothing, so this run does not show what the gate is for")
  fi
  # In a cloud run the measure is a control as well. On EKS every pod new to
  # its node was answered for about a second, so a pod without the gate that
  # the API server never answered means the question reached nobody there,
  # and the silence behind the gate would prove nothing.
  if [ "$CHECKS" = gate ]; then
    if grep -q '^api-server answered$' <<<"$ungated"; then
      pass "control: without the gate, the same pod got an answer from the API server from its first instant, so the silence behind the gate is the gate's"
    else
      fail "control: without the gate, the same pod got no answer from the API server either, so the silence behind the gate proves nothing: $(sort <<<"$ungated" | uniq -c | tr -s ' ' | paste -sd ';' -)"
    fi
  fi
  first="$(first_instant_pod e2e-first-instant gate)"
  door="$(awk '$1 == "mcp-server" {print $2; exit}' <<<"$first")"
  refused="$(awk '$1 == "internet" || $1 == "api-server" || $1 == "kube-system"' <<<"$first")"
  unreported=""
  for probe in internet api-server kube-system; do grep -q "^$probe " <<<"$first" || unreported="$unreported $probe"; done
  if [ "$door" = answered ]; then
    pass "control: a pod made from the agents' Job reaches the MCP server on its first try after the gate"
  else
    fail "control: a pod made from the agents' Job did not reach the MCP server on its first try, so its silence below proves nothing: $(kubectl -n agents get pod e2e-first-instant -o jsonpath='{.status.phase}' 2>/dev/null) $(sort <<<"$first" | uniq -c | tr -s ' ' | paste -sd ';' -)"
  fi
  if [ -n "$unreported" ]; then
    fail "a pod made from the agents' Job reported nothing for:$unreported, so its silence proves nothing"
  elif ! grep -q ' answered$' <<<"$refused"; then
    pass "a pod made from the agents' Job, asking from its first instant, got no answer from the API server, a pod in kube-system or the internet ($(wc -l <<<"$refused" | tr -d ' ') tries in 3 s)"
  else
    fail "a pod made from the agents' Job got an answer at its first instant: $(grep ' answered$' <<<"$refused" | sort | uniq -c | tr -s ' ' | paste -sd ';' -)"
  fi
  kubectl -n agents delete pod e2e-first-instant --wait=false >/dev/null 2>&1

fi

kubectl delete pod probe --wait=false >/dev/null 2>&1
printf '\n'; printf '%s\n' "${results[@]}"
[ "${#measured[@]}" -gt 0 ] && printf '  measured  %s\n' "${measured[@]}"
if [ -n "${E2E_RESULTS:-}" ]; then
  { printf '%s\n' "${results[@]}"; printf '\n--measured--\n'; printf '%s\n' "${measured[@]}"; } | python3 -c '
import json, os, sys
out, mode = sys.argv[1:]
lines = sys.stdin.read().split("\n--measured--\n")
checks = [{"name": l[6:].strip(), "passed": l.startswith("PASS")} for l in lines[0].splitlines() if l.strip()]
measured = [l for l in (lines[1] if len(lines) > 1 else "").splitlines() if l.strip()]
# CHECKS=gate comes after other steps of a cloud run have written their
# checks: it adds to what is there. Every other mode writes the file anew.
d = json.load(open(out)) if mode == "gate" and os.path.exists(out) else {"checks": [], "measured": []}
d["checks"] += checks
d.setdefault("measured", []).extend(measured)
json.dump(d, open(out, "w"), indent=1)' "$E2E_RESULTS" "$CHECKS"
fi
exit "$failed"
