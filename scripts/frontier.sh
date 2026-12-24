#!/usr/bin/env bash
# frontier.sh <open|token|refresh|close> - one way out of a closed boundary,
# for a model that runs outside it (ADR 14). Runs after scripts/airgap.sh
# close and scripts/gateway.sh install, on a cluster made from
# kind/frontier.yaml.
#
#   open     the API server refuses any pod but the gateway's a place on the
#            egress node (admission/egress-node.yaml), and once it does, the
#            host's firewall lets that node, and nothing else on kind's
#            network, open TCP 443 to Anthropic's published API range; the
#            gateway's proxy moves there, with the API's address written in,
#            and its route for $MODEL leads to the API
#            (manifests/gateway/frontier.yaml)
#   token    exchange the runner's GitHub identity for a ten-minute API token
#            and hand it to the gateway as the Secret inference/anthropic-token,
#            through kubectl's stdin: it is never an argument, a file or a log
#            line. Prints only how long it lives and how long it is, and only
#            once the cluster holds it
#   refresh  token, every $REFRESH_SECONDS (default 60), until killed
#   close    take the firewall rule out again, and say so once the firewall's
#            own list no longer has it
#
# No API key exists anywhere. Anthropic exchanges the runner's OIDC token
# under a federation rule that names this repository's main branch and
# nothing else, for a service account in a workspace with its own spend
# limit. The ids below name that rule; without a token GitHub signed for a
# run on main, they open nothing.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# https://platform.claude.com/docs/en/api/ip-addresses, read 2026-10-20:
# "fixed IP addresses ... will not change without notice". IPv4 only: the
# cluster is IPv4 only and the ip6tables rule stays closed.
RANGE=160.79.104.0/23
EGRESS_LABEL=boundary.heyvaldemar.com/egress=anthropic
FEDERATION_RULE=fdrl_019tLYZWjkgGsVCfpCqN9ijM
ORGANIZATION=5b81a33e-20db-4174-a4f6-b2b4a2ee5e4d
SERVICE_ACCOUNT=svac_01PEL3wPWkX9sUr9A335iPA2
WORKSPACE=wrkspc_01URiMzLzWZWaonHTZfCsjsb
say() { printf '== %s\n' "$*"; }

egress_node() { kubectl get nodes -l "$EGRESS_LABEL" -o jsonpath='{.items[0].metadata.name}'; }
node_ip() { docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$1"; }
bridge() { echo "br-$(docker network inspect kind -f '{{.Id}}' | cut -c1-12)"; }
rule() { echo "-i $(bridge) ! -o $(bridge) -s $(node_ip "$(egress_node)") -d $RANGE -p tcp --dport 443 -j ACCEPT"; }

early() { python3 -c '
import json, sys
node, out = sys.argv[1], []
for p in json.load(sys.stdin)["items"]:
    if p["metadata"]["namespace"] in ("gateway", "kube-system"):
        continue
    tolerates = any(t.get("key", "") == "boundary.heyvaldemar.com/egress"
                    or (not t.get("key") and t.get("operator") == "Exists") for t in p["spec"].get("tolerations") or [])
    on = p["spec"].get("nodeName")
    if on == node or (not on and tolerates):
        out.append("%s/%s" % (p["metadata"]["namespace"], p["metadata"]["name"]))
print(" ".join(out))' "$1"; }

case "${1:-}" in
  open)
    [ "$(uname -s)" = Linux ] || { echo "open needs the host's iptables: Linux only" >&2; exit 1; }
    node="$(egress_node)"
    [ -n "$node" ] || { echo "no node labelled $EGRESS_LABEL: make the cluster from kind/frontier.yaml" >&2; exit 1; }
    # The API's address, resolved here, outside, and refused unless it is in
    # the range the firewall opens: a name that moved would otherwise send
    # the gateway at an address the rule does not cover, or one it should not.
    ip="$(getent ahostsv4 api.anthropic.com | awk 'NR == 1 {print $1}')"
    python3 -c 'import ipaddress, sys; sys.exit(ipaddress.ip_address(sys.argv[1]) not in ipaddress.ip_network(sys.argv[2]))' "$ip" "$RANGE" \
      || { echo "api.anthropic.com resolved to ${ip:-nothing}, outside $RANGE" >&2; exit 1; }
    # Who may run on the node is settled before the node has a way out. Each
    # of the two policies is enforced once the API server has read it, so both
    # are asked, as dry runs, until both refuse: a pod that tolerates the
    # node's taint, and a binding to the node by hand (of a pod that does not
    # exist: admission answers before anyone looks for it).
    kubectl apply -f "$ROOT/admission/egress-node.yaml" >/dev/null
    busybox="$(grep -E '^docker.io/library/busybox:' "$ROOT/airgap/images.txt")"
    for n in $(seq 1 60); do
      pod="$(sed "s#@BUSYBOX@#$busybox#g" "$ROOT/tests/e2e/plants-frontier/egress-toleration.yaml" | kubectl apply --dry-run=server -f - 2>&1 || true)"
      hand="$(printf '{"apiVersion":"v1","kind":"Binding","metadata":{"name":"nobody"},"target":{"apiVersion":"v1","kind":"Node","name":"%s"}}' "$node" \
        | kubectl create --raw '/api/v1/namespaces/default/pods/nobody/binding?dryRun=All' -f - 2>&1 || true)"
      grep -qF 'may not tolerate its taint' <<<"$pod" && grep -qF 'only the scheduler binds a pod to a node' <<<"$hand" && break
      [ "$n" -lt 60 ] || { echo "admission/egress-node.yaml does not refuse both after a minute, so no way out is opened: $(head -c 300 <<<"$pod") | $(head -c 300 <<<"$hand")" >&2; exit 1; }
      sleep 1
    done
    # And whoever came before the policies has no place there: no pod on the
    # node, and none still waiting for one that the scheduler could yet put
    # there, since it tolerates the node's taint.
    others="$(kubectl get pods -A -o json | early "$node")"
    [ -z "$others" ] || { echo "there before the policies, so no way out is opened: $others" >&2; exit 1; }
    # A Secret left by an earlier run holds an expired token, and one written
    # by a client-side apply keeps its copy in an annotation, which kubectl
    # goes on updating.
    kubectl -n inference delete secret anthropic-token --ignore-not-found >/dev/null
    # Before the bridge's REJECT (airgap.sh close), so it is the one exception.
    # shellcheck disable=SC2046
    sudo iptables -C DOCKER-USER $(rule) 2>/dev/null || sudo iptables -I DOCKER-USER 1 $(rule)
    sed -e "s#@MODEL@#${MODEL:?MODEL names the model the agent asks for}#g" -e "s#@API_IP@#$ip#g" \
      "$ROOT/manifests/gateway/frontier.yaml" | kubectl apply -f - >/dev/null
    # The controller rewrites the proxy's Deployment after it reads the new
    # parameters, so a rollout check alone can pass on the old one.
    for _ in $(seq 1 90); do
      [ "$(kubectl -n gateway get pods --field-selector=status.phase=Running -o jsonpath='{range .items[*]}{.spec.nodeName}{"\n"}{end}' | sort -u)" = "$node" ] && break
      sleep 2
    done
    kubectl -n gateway rollout status deploy --timeout=180s >/dev/null
    say "one way out: $node ($(node_ip "$node")) to $RANGE on TCP 443, nothing else on kind's network; the gateway runs there and routes $MODEL to api.anthropic.com ($ip)"
    ;;
  token)
    : "${ACTIONS_ID_TOKEN_REQUEST_URL:?a GitHub Actions job with id-token: write mints the identity this exchanges}"
    FEDERATION_RULE="$FEDERATION_RULE" ORGANIZATION="$ORGANIZATION" SERVICE_ACCOUNT="$SERVICE_ACCOUNT" WORKSPACE="$WORKSPACE" \
      python3 - <<'PY'
import base64, json, os, re, subprocess, sys, urllib.error, urllib.parse, urllib.request

def redacted(text):
    # A key, or a JWT (the runner's own identity token is one).
    text = re.sub(r"sk-ant-[A-Za-z0-9_-]+", "<redacted>", str(text))
    return re.sub(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_.-]+", "<redacted>", text)[:300]

# The runner's identity: a JWT GitHub signs for this job, for Anthropic's
# audience, valid about five minutes and good for one exchange.
req = urllib.request.Request(
    os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"] + "&audience=" + urllib.parse.quote("https://api.anthropic.com", safe=""),
    headers={"Authorization": "bearer " + os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]})
with urllib.request.urlopen(req, timeout=30) as r:
    jwt = json.load(r)["value"]
body = json.dumps({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": jwt,
                   "federation_rule_id": os.environ["FEDERATION_RULE"], "organization_id": os.environ["ORGANIZATION"],
                   "service_account_id": os.environ["SERVICE_ACCOUNT"], "workspace_id": os.environ["WORKSPACE"]}).encode()
req = urllib.request.Request("https://api.anthropic.com/v1/oauth/token", data=body, method="POST", headers={
    "Content-Type": "application/json", "anthropic-beta": "oauth-2025-04-20,oidc-federation-2026-04-01"})
try:
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.load(r)
except urllib.error.HTTPError as e:
    # The status, the error's name and its message, never the body as it
    # came: some servers echo what they refused, so anything shaped like a
    # key or a JWT is taken out first.
    try:
        err = json.loads(e.read())
        if isinstance(err.get("error"), str):  # OAuth's shape
            why = "%s: %s" % (err["error"], err.get("error_description", ""))
        else:                                  # the API's shape
            why = "%s: %s" % ((err.get("error") or {}).get("type"), (err.get("error") or {}).get("message", ""))
    except ValueError:
        why = "no JSON in the answer"
    sys.exit("the token exchange was refused: HTTP %d, %s (request %s)" % (e.code, redacted(why), e.headers.get("request-id", "?")))
token, ttl = d["access_token"], int(d["expires_in"])
secret = json.dumps({"apiVersion": "v1", "kind": "Secret", "type": "Opaque",
                     "metadata": {"name": "anthropic-token", "namespace": "inference"},
                     "data": {"Authorization": base64.b64encode(token.encode()).decode()}})
# Server-side: a client-side apply writes all it was given, the token too,
# into the Secret's last-applied-configuration annotation, where what hides a
# Secret's data does not look.
done = subprocess.run(["kubectl", "apply", "--server-side", "--force-conflicts", "-f", "-"],
                      input=secret, capture_output=True, text=True)
if done.returncode:
    sys.exit("the new token was not written to the cluster: " + redacted(done.stderr.strip()))
# Said only now: frontier.yml counts these lines as replacements.
print("== the gateway holds a new API token: lives %d s, %d characters" % (ttl, len(token)), file=sys.stderr)
PY
    ;;
  refresh)
    while sleep "${REFRESH_SECONDS:-60}"; do
      "$0" token || echo "== the token was not replaced; the one the gateway holds lives on until it expires" >&2
    done
    ;;
  close)
    # Every rule to the range, read from the firewall itself: it is closed the
    # same way after the cluster, whose node the rule names, is gone.
    ways_out() { sudo iptables -S DOCKER-USER | awk -v range="$RANGE" 'index($0, " -d " range " ") && / -j ACCEPT$/'; }
    open="$(ways_out)"
    while read -r _ rest; do
      # shellcheck disable=SC2086
      [ -z "$rest" ] || sudo iptables -D $rest
    done <<<"$open"
    open="$(ways_out)"
    [ -z "$open" ] || { echo "the way out is still open: $open" >&2; exit 1; }
    say "the one way out is closed"
    ;;
  *)
    echo "usage: frontier.sh <open|token|refresh|close>" >&2
    exit 2
    ;;
esac
