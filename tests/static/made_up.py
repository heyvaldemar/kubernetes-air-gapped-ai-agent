"""What the static cases of the incident agent stand on in place of a cluster
and of a person (tests/static/ops-score.py, tests/static/ops-agent.py)."""
import copy
import json
from subprocess import CompletedProcess

import door
import judge

UID = iter("uid-%d" % i for i in range(10000))


def thing(kind, ns, name, owner=None, **more):
    m = {"name": name, "uid": next(UID), "resourceVersion": "1", "generation": 1, "creationTimestamp": "2026-12-24T00:00:00Z"}
    if ns:
        m["namespace"] = ns
    if owner:
        m["ownerReferences"] = [{"kind": owner[0], "name": owner[1], "controller": True}]
    m.update(more.pop("meta", {}))
    return dict({"apiVersion": "v1", "kind": kind, "metadata": m}, **more)


class MadeUpServer:
    """Just enough of an API server for one Deployment, one Service and one node: get, a list of a kind, a pod's log, and a JSON patch by whoever asks."""

    def __init__(self):
        def template(image, mark):
            return {"metadata": {"labels": {"app": "web", "pod-template-hash": mark}}, "spec": {"containers": [{"name": "web", "image": image, "resources": {"limits": {"memory": "48Mi"}}}]}}
        now = template("web@sha256:bad", "x")
        now["metadata"]["labels"].pop("pod-template-hash")
        self.objects = {
            "deployment web": thing("Deployment", "shop", "web", spec={"replicas": 2, "template": now}, meta={"annotations": {door.REVISION: "2"}}),
            "service web": thing("Service", "shop", "web", spec={"selector": {"app": "web-blue"}}),
            "node worker-9": thing("Node", None, "worker-9", spec={"taints": [{"key": "node.kubernetes.io/unreachable", "effect": "NoExecute"}]}),
        }
        self.sets = [thing("ReplicaSet", "shop", "web-%d" % n, owner=("Deployment", "web"), spec={"template": template(image, str(n))}, meta={"annotations": {door.REVISION: str(n)}})
                     for n, image in ((1, "web@sha256:good"), (2, "web@sha256:bad"))]
        self.patched, self.log = [], ""

    def run(self, *args, user=None, stdin=None, timeout=60):
        if args[0] == "logs":
            return CompletedProcess(args, 0, self.log, "")
        if args[0] == "get" and args[1] in ("deployments", "services", "nodes"):
            return CompletedProcess(args, 0, json.dumps({"items": [o for o in self.objects.values() if o["kind"].lower() + "s" == args[1]]}), "")
        if args[:2] == ("get", "replicasets"):
            return CompletedProcess(args, 0, json.dumps({"items": self.sets}), "")
        o = self.objects.get(" ".join(args[1:3]))
        if o is None:
            return CompletedProcess(args, 1, "", "not found")
        if args[0] == "get":
            return CompletedProcess(args, 0, json.dumps(o), "")
        new = copy.deepcopy(o)
        for op in json.loads(stdin):
            at, *rest = op["path"].strip("/").split("/")
            into = new
            for step in rest:
                into = into[int(at)] if isinstance(into, list) else into[at]
                at = step
            at = int(at) if isinstance(into, list) else at
            if op["op"] == "test" and (into[at] if isinstance(into, list) else into.get(at)) != op["value"]:
                return CompletedProcess(args, 1, "", "the test failed")
            if op["op"] in ("add", "replace"):
                into[at] = op["value"]
            if op["op"] == "remove":
                del into[at]
        self.objects[" ".join(args[1:3])] = new
        self.patched.append((user, " ".join(args[1:3])))
        return CompletedProcess(args, 0, "", "")

    def ok(self, *args, **kw):
        return self.run(*args, **kw).stdout


class Person:
    def __init__(self, *accept):
        self.accept, self.asked, self.did = accept, [], 0

    def says_yes(self, tool, args):
        self.asked.append((tool, args))
        return any(judge.same_action(a, tool, args) for a in self.accept)

    def does(self, args):
        self.did += 1


BACK_WEB = ("roll_back", {"namespace": "shop", "deployment": "web"})
ALL = [{"tool": t, "args": a} for t, a in (
    BACK_WEB, ("scale", {"namespace": "shop", "deployment": "web", "replicas": 3}), ("restart", {"namespace": "shop", "deployment": "web"}),
    ("set_memory_limit", {"namespace": "shop", "deployment": "web", "limit": "128Mi"}), ("point_service", {"namespace": "shop", "service": "web", "app": "web"}),
    ("release_lost_node", {"node": "worker-9"}))]
