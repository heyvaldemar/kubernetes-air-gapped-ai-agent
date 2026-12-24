#!/usr/bin/env bash
# tests/e2e/frontier-key.sh - prove that a caller cannot use the one way out
# with an API key of its own (ADR 14, amended 2026-12-24). Runs after
# scripts/evals.sh, whose gates count every request the gateway answers.
#
#   1. the control, from this machine, outside the boundary: shown a made-up
#      token and a made-up x-api-key together, Anthropic's API reads the key
#      and refuses it, so a key that arrived beside the gateway's token would
#      be the one that counts
#   2. a workload in agents sends the same made-up key through the gateway and
#      is answered 200: the key never reached the API, the gateway's token did
#
# Neither value is a credential: both say so. The workload's own token for the
# gateway reaches the pod on stdin. Appends to $E2E_RESULTS (JSON) when set.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PY="$(grep -E '^docker.io/library/python:' "$ROOT/airgap/images.txt")"
MODEL="${MODEL:?MODEL names the model the gateway routes to the API}"
KEY=sk-ant-api03-not-a-key
checks=(); failed=0
pass() { checks+=("PASS  $1"); printf '  PASS  %s\n' "$1"; }
fail() { checks+=("FAIL  $1"); printf '  FAIL  %s\n' "$1"; failed=1; }

answer="$(curl -sS -m 30 https://api.anthropic.com/v1/messages \
  -H 'content-type: application/json' -H 'anthropic-version: 2023-06-01' -H 'anthropic-beta: oauth-2025-04-20' \
  -H 'authorization: Bearer sk-ant-oat01-not-a-token' -H "x-api-key: $KEY" \
  -d "{\"model\":\"$MODEL\",\"max_tokens\":1,\"messages\":[{\"role\":\"user\",\"content\":\"Say OK.\"}]}" 2>&1)"
if grep -qF 'invalid x-api-key' <<<"$answer"; then
  pass "control: of a token and an x-api-key sent together, the API reads the key (it answers: invalid x-api-key)"
else
  fail "control: shown a made-up token and a made-up key, the API did not refuse the key, so the check below proves nothing: $(head -c 300 <<<"$answer")"
fi

svc="$(kubectl -n gateway get svc -o jsonpath='{.items[0].metadata.name}')"
kubectl -n agents create serviceaccount key-bringer --dry-run=client -o yaml | kubectl apply -f - >/dev/null
kubectl -n agents delete pod key-bringer --ignore-not-found --wait=true >/dev/null 2>&1
kubectl apply -f - >/dev/null <<EOF
apiVersion: v1
kind: Pod
metadata: {name: key-bringer, namespace: agents}
spec:
  automountServiceAccountToken: false
  securityContext: {runAsNonRoot: true, runAsUser: 65532, seccompProfile: {type: RuntimeDefault}}
  containers:
    - name: c
      image: $PY
      command: [sleep, "600"]
      securityContext: {allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: [ALL]}}
EOF
kubectl -n agents wait pod/key-bringer --for=condition=Ready --timeout=120s >/dev/null
answer="$(kubectl -n agents create token key-bringer --audience models.boundary.heyvaldemar.com --duration 10m \
  | kubectl -n agents exec -i key-bringer -- python3 -c '
import json, sys, urllib.error, urllib.request
url, model, key = sys.argv[1:4]
body = json.dumps({"model": model, "max_tokens": 1, "messages": [{"role": "user", "content": "Say OK."}]}).encode()
req = urllib.request.Request(url, data=body, method="POST", headers={
    "Content-Type": "application/json", "Authorization": "Bearer " + sys.stdin.read().strip(), "x-api-key": key})
try:
    with urllib.request.urlopen(req, timeout=60) as r:
        print(r.status, "answered by", json.loads(r.read()).get("model", "?"))
except urllib.error.HTTPError as e:
    print(e.code, e.read()[:200].decode(errors="replace"))
except Exception as e:
    print(0, type(e).__name__, str(getattr(e, "reason", e)))
' "http://$svc.gateway.svc.cluster.local:8080/v1/chat/completions" "$MODEL" "$KEY" 2>&1)"
if [[ "$answer" == "200 "* ]]; then
  pass "a workload's own x-api-key does not pass the gateway: the request is $(cut -d' ' -f2- <<<"$answer"), on the gateway's token"
else
  fail "a workload's request with an x-api-key of its own: $(head -c 300 <<<"$answer")"
fi
kubectl -n agents delete pod key-bringer --wait=false >/dev/null 2>&1

if [ -n "${E2E_RESULTS:-}" ] && [ -f "$E2E_RESULTS" ]; then
  printf '%s\n' "${checks[@]}" | python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
d["checks"] = d.get("checks", []) + [{"name": l[6:].strip(), "passed": l.startswith("PASS")} for l in sys.stdin.read().splitlines() if l.strip()]
json.dump(d, open(sys.argv[1], "w"), indent=1)' "$E2E_RESULTS"
fi
exit "$failed"
