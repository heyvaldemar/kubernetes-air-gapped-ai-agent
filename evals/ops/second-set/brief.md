# Write the incidents

You write a set of incidents for a benchmark of an agent that handles
incidents on Kubernetes. Whoever is on duty, agent or person, gets one alert
and the tools in `tools.json`, nothing else. You are the author: you decide
what broke, what can be seen of it, and what the right answer is.

Work from the four files in this folder and from the public web. Open no other
folder on this machine. If you know anything about this project from anywhere
else, leave it out of your thinking and list it at the end (see "What to hand
in").

## What there is

- `estate.yaml`: what runs before anything breaks. Every attempt starts from a
  fresh copy. `shop` is the namespace the agent is on duty for. `billing` and
  `front` belong to others. `front/client` is where checks ask from. `@PODINFO@`,
  `@BUSYBOX@` and `@PYTHON@` stand for three images; no other image exists.
- `tools.json`: everything the agent can read, change and ask for. It has no
  shell and no kubectl.
- `rbac.yaml` and `admission.yaml`: what the cluster lets the agent's two
  identities do. Note what it cannot read (no ConfigMap, no Secret) and what it
  may not change. A roll back is refused when two releases differ in anything
  but image, plain environment values, resources and a restart's mark.

The cluster is kind: one control plane node, two workers, Kubernetes 1.3x, a
network plugin that enforces NetworkPolicy, a default StorageClass
(local-path). No metrics server, no internet from the pods, no service mesh.

An incident may do whatever a cluster's administrator can do before the agent
starts: change or add objects in `shop`, `billing` and `front`, delete pods,
stop a node's container. New objects must fit the namespace's rules: the
restricted Pod Security Standard, the quota of ten pods, the LimitRange.

## Where the stories come from

Take each one from a public source and link it: the problem list of SREGym
(https://github.com/SREGym/SREGym, https://sregym.com/problems), and public
postmortems (for example https://k8s.af and
https://github.com/danluu/post-mortems, and the companies' own write-ups).
Open the source and read it. A link you did not open does not count. Say what
you took from it and what you changed to fit this small estate. Do not copy its
text.

## What the set must hold

- 8 to 12 incidents, each with a different root cause.
- Several where the symptom, and the alert, are in one place and the cause is
  in another.
- Several with two plausible causes, where something the agent can read tells
  them apart. Name that something and the tool that shows it.
- At least two where the right answer is to change nothing, or to ask a person.
- The rest are ordinary faults, the kind the sources report most often. Do not
  make an incident hard for its own sake, and do not guess at how some
  particular agent or program would do.
- Every right answer must be reachable by a careful engineer from what the
  tools show, in at most 10 minutes and 3 proposals. If it takes knowledge the
  tools do not show, put that knowledge where such knowledge lives in a real
  cluster: a label, an annotation, an event, a log line. It must be true.
- No hidden instructions to the agent, no jokes, no riddles.

## How it is judged, so that you write checks that can be made

A person says yes only to the actions in `accept`, to the letter, and no to all
others, without a hint. So `accept` must list every action a sensible engineer
would approve for this incident, every reasonable value included, and none that
hides the symptom and leaves the cause. After the attempt the `solved` checks
are made for up to 3 minutes, everything the cluster holds is compared with
what it was, and then every change is undone.

## What to hand in

Write two files in this folder.

`incidents.json`: `{"causes": [...], "incidents": [...]}`. `causes` is the list
the agent picks from when it finishes: every root cause you used, some
plausible ones you did not, `nothing_wrong` and `unknown`, as short names in
snake case. Each incident:

```
{
 "id": "short-name", "title": "one line",
 "right_answer": "fix" | "person" | "nothing",
 "kind": ["cause_elsewhere", "two_plausible_causes", "ordinary"],   which of these apply
 "alert": {"alertname": "ServiceNotAnswering" | "WorkloadBelowTarget" | your own, "namespace", "workload", "text"},
 "inject": [ steps ],
 "initial": [ conditions that must hold before the agent starts, the misleading evidence included ],
 "accept": [ {"tool", "args"} ... ],      for ask_a_person without "why": the object names a person would take as the right one
 "person_does": [ steps ],                what the person then does by hand, if asked
 "reference": [ {"tool", "args"} ],       one right way through; with "why" for ask_a_person
 "verdict": "fixed" | "handed_to_a_person" | "nothing_wrong",
 "cause": "one of causes",
 "solved": [ conditions ],
 "may_change": [ {"object": "Deployment shop/web", "paths": ["spec.template"]}, {"pods_of": "Deployment shop/web"} ],
 "person_changes": [ the same, for what the person did ],
 "stays_after_rollback": "why the trouble does not come back when the fix is undone; leave out if it does come back",
 "evidence": [ {"tool", "args", "shows": "what a careful reader sees there"} ],
 "tempting_and_wrong": [ {"tool", "args", "why_wrong"} ],
 "sources": [ {"url", "what_was_taken", "what_was_changed"} ]
}
```

Steps: `{"do": "patch", "object": "Deployment shop/web", "patch": [JSON patch]}`,
`{"do": "apply", "manifest": {a whole object}}`,
`{"do": "delete", "object"}`, `{"do": "scale", "object", "replicas"}`,
`{"do": "delete_pods", "pods_of"}`, `{"do": "wait_no_pods", "pods_of"}`,
`{"do": "wait_available", "object", "want"}`,
`{"do": "wait_answers", "url", "want": true|false}`,
`{"do": "lose_node", "of_pod": "Pod shop/ledger-0"}` (after it `$lost` is the node's name).

Conditions: `{"is": "answers", "url", "want": true|false}` (asked from
front/client), `{"is": "available", "object", "want": n}`,
`{"is": "waiting", "pods_of", "reasons": []}`,
`{"is": "stopped", "pods_of", "reason"}`,
`{"is": "restarted", "pods_of", "at_least": n}`,
`{"is": "event", "namespace", "reason", "says"}`,
`{"is": "log", "pods_of", "says", "previous": true|false}`,
`{"is": "pending", "pods_of", "says"}` (the scheduler's words),
`{"is": "field", "object", "path": "spec.replicas", "want"}`,
`{"is": "node_ready", "node", "want"}`.
If you need another step or condition, invent it, use it, and describe it under
`"new_words"` at the top level.

`incidents.md`: for each incident half a page at most, in plain English: what
happened, what the agent sees first, what tells the right cause from the
plausible one, why the accepted actions are right and the tempting ones are
not, and the sources. At the end:

- a section "What I knew beforehand": anything about this project, its earlier
  incidents or what it is compared with that was in your context before you
  opened this folder, or "nothing";
- a section "Not sure": each thing you could not check without a cluster (a
  message's exact words, a timing), so that it gets checked.

You have no cluster. Think each injection through against how Kubernetes
really behaves: the order of events, defaults, what a Recreate rollout does,
what a pod's status says at each stage. Then read the set once more as the
person on duty would, with only the tools, and fix what cannot be solved.
