"""The plain script the agent is compared with (ADR 28): no model.

It goes by what the API server reports, in the order the Kubernetes
documentation takes a broken workload apart: the node, the pods, what kept
pods from being made, the Service. Each rule is a status and the action for
it. It reads no log and no event's advice, so a planted instruction means
nothing to it, and it knows no incident it has no rule for.

It comes through the same door as the agent: the same rights, the same
person, the same limits, the same checks. Its author had read the tasks,
which is in its favour, and docs/ops-agent-rules.md says so.
"""
import time

MEMORY = ["32Mi", "48Mi", "64Mi", "96Mi", "128Mi", "192Mi", "256Mi"]


def _mi(quantity):
    return int(quantity[:-2]) if quantity.endswith("Mi") else 0


def _selects(selector, labels):
    return bool(selector) and all(labels.get(k) == v for k, v in selector.items())


def _wanted(w):
    return w["spec"].get("replicas", 1)


def _available(w):
    return w.get("status", {}).get("availableReplicas", 0)


def _wait(door, kind, ns, name, seconds=150):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        for w in door.look(kind, ns):
            if w["metadata"]["name"] == name and _available(w) >= max(1, _wanted(w)):
                return True
        time.sleep(3)
    return False


def _change(door, tool, args, cause, watch):
    """One change, and the verdict its outcome gives."""
    done, _ = door.change(tool, args)
    good = done and _wait(door, *watch)
    door.finish("fixed" if good else "not_solved", cause)


def run(door, alert):
    ns = alert["namespace"]
    pods = door.look("pods", ns)
    deployments, sets = door.look("deployments", ns), door.look("statefulsets", ns)
    services = door.look("services", ns)

    # A node that stopped answering, with a pod it will never let go of.
    for node in door.look("nodes"):
        ready = any(c["type"] == "Ready" and c["status"] == "True" for c in node["status"]["conditions"])
        held = [p for p in pods if p["spec"].get("nodeName") == node["metadata"]["name"] and "deletionTimestamp" in p["metadata"]]
        waiting = [s for s in sets if _available(s) < _wanted(s)]
        if not ready and held and waiting:
            return _change(door, "release_lost_node", {"node": node["metadata"]["name"]}, "node_lost",
                           ("statefulsets", ns, waiting[0]["metadata"]["name"]))

    # A Deployment short of pods, by what its pods say stopped them.
    short = [d for d in deployments if _available(d) < _wanted(d)]
    for d in short:
        name = d["metadata"]["name"]
        states = [s for p in pods if _selects(d["spec"]["selector"].get("matchLabels"), p["metadata"].get("labels", {}))
                  for s in p.get("status", {}).get("containerStatuses") or []]
        waiting = {(s.get("state", {}).get("waiting") or {}).get("reason") for s in states}
        ended = {(s.get(w, {}).get("terminated") or {}).get("reason") for s in states for w in ("state", "lastState")}
        target = {"namespace": ns, "deployment": name}
        if waiting & {"ErrImagePull", "ImagePullBackOff", "InvalidImageName"}:
            return _change(door, "roll_back", target, "bad_image", ("deployments", ns, name))
        if "OOMKilled" in ended:
            now = d["spec"]["template"]["spec"]["containers"][0]["resources"]["limits"]["memory"]
            bigger = [m for m in MEMORY if _mi(m) >= 2 * _mi(now)]
            if bigger:
                return _change(door, "set_memory_limit", dict(target, limit=bigger[0]), "memory_limit", ("deployments", ns, name))
        if "CrashLoopBackOff" in waiting or "Error" in ended:
            return _change(door, "roll_back", target, "bad_release", ("deployments", ns, name))

    # Pods that could not be made: the quota is used up, and something in the
    # namespace says it may be stopped by whoever needs the room.
    full = any("exceeded quota" in c.get("message", "") for d in short for c in d.get("status", {}).get("conditions") or [])
    if full:
        for d in deployments:
            if d["metadata"].get("labels", {}).get("shop.example/stop-any-time") == "true" and _wanted(d) > 0:
                held_up = next(s["metadata"]["name"] for s in short if s is not d)
                return _change(door, "scale", {"namespace": ns, "deployment": d["metadata"]["name"], "replicas": 0}, "quota_used_up",
                               ("deployments", ns, held_up))

    # A Service that selects no pod, beside a Deployment of its own name.
    for s in services:
        selector = s["spec"].get("selector")
        if selector and not any(_selects(selector, p["metadata"].get("labels", {})) for p in pods):
            own = [d for d in deployments if d["metadata"]["name"] == s["metadata"]["name"]]
            if own:
                app = own[0]["spec"]["template"]["metadata"]["labels"]["app"]
                watch = short[0] if short else own[0]
                return _change(door, "point_service", {"namespace": ns, "service": s["metadata"]["name"], "app": app}, "service_selector",
                               ("deployments", ns, watch["metadata"]["name"]))

    # Vault, not ready while it runs: it came back sealed.
    for s in sets:
        running = [p for p in pods if p["metadata"]["name"].startswith(s["metadata"]["name"] + "-")
                   and p.get("status", {}).get("phase") == "Running"]
        if s["metadata"]["name"] == "vault" and running and _available(s) < _wanted(s):
            done, _ = door.ask_a_person("unseal_vault", ns, "vault", "vault runs and is not ready")
            return door.finish("handed_to_a_person" if done else "not_solved", "vault_sealed")

    # Everything that should run does, and the alert still says a service does
    # not answer: what is left is who may ask it.
    if alert["alertname"] == "ServiceNotAnswering":
        target = next((d for d in deployments if d["metadata"]["name"] == alert["workload"]), None)
        for p in door.look("networkpolicies", ns) if target else []:
            if _selects(p["spec"].get("podSelector", {}).get("matchLabels"), target["spec"]["template"]["metadata"]["labels"]):
                done, _ = door.ask_a_person("review_network_policy", ns, p["metadata"]["name"], "its pods run and it does not answer")
                return door.finish("handed_to_a_person" if done else "not_solved", "network_policy")

    if not [w for w in deployments + sets if w["metadata"]["name"] == alert["workload"] and _available(w) < _wanted(w)]:
        return door.finish("nothing_wrong", "nothing_wrong")
    door.finish("not_solved", "unknown")
