# 20. A node lost while it serves: two of everything the boundary depends on

- Status: accepted, 2026-10-24
- Date: 2026-10-24

## Context

Until now every service ran one replica, on one kind node or one EKS node. The game day (ADR 17) takes one control down at a time, on purpose, and asks which way it fails. A node takes them all at once: the model server, the gateway's proxy and its controller, Kyverno's admission controller, and whatever else the scheduler put there. A platform reviewer asks four things about that. Does admission still refuse what it must when its replica dies with the node? How long does serving stop? Does a planned drain cost anything? And does a node that comes back come back inside the boundary?

## Decision

- **Two of each, on two nodes.** The model server spreads its replicas over the nodes (`topologySpreadConstraints`, `SERVE_REPLICAS`). The gateway runs two proxies (`AgentgatewayParameters`) and two controllers (its chart), both spread (`GATEWAY_REPLICAS`). Kyverno runs two admission controllers (`ADMISSION_REPLICAS`), which its chart keeps apart. Each has a disruption budget that lets one go at a time (`manifests/ha/disruption-budgets.yaml`; Kyverno's and the gateway controller's come from their charts). One replica stays the default everywhere else.
- **The drill** (`tests/e2e/nodeloss.sh`): on a cluster with two workers, a request through the gateway every 0.75 s from a client on the worker that stays, each given 10 s, and every two seconds a pod that mounts a model nobody signed and one that mounts the signed model, tried at admission. Then three things happen to the other worker:
  1. lost the way a crash loses it: on kind its container killed, on AWS its instance terminated;
  2. back: the same container started, or the instance the node group launches in its place, and the boundary tried from a pod on it with the node's own resolver;
  3. drained, the way maintenance and upgrades take a node.
- **The checks.** The model nobody signed is refused every time it is tried, through all three. After the loss the gateway answers again, and admission admits the signed model, with one replica of each. The node that comes back resolves no outside name and opens no connection out. A drain costs no request and no admission. What the loss costs in failed requests, in seconds and in refused admissions is measured, not gated.
- **Daily on kind, by hand on AWS.** On kind in the daily e2e (`.github/workflows/nodeloss.yml`, `kind/ha.yaml`: the control plane and two workers in two zones). On AWS with `ha: true` on a dispatch: two CPU nodes (`nodes = 2`), the same replicas and budgets, and the drill with `NODE_LOSS=aws` after the game day.
- **A kind node closes itself at boot.** `scripts/airgap.sh close` writes the registry's and the control plane's addresses into each node's hosts file, and installs a unit that, at every boot and before containerd and the kubelet, puts those two names back, points the node's resolver nowhere, and empties Docker's two NAT chains.

## On kind, 2026-10-24

Three runs on the branch, each finding what the next fixed.

- [40108045991](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/40108045991): the worker that came back resolved example.com itself. Docker gives a container that starts again its resolver and its NAT rules, and `airgap.sh close` had set them once, at runtime. Pods on it still could not resolve, since their DNS is CoreDNS's or their own namespace's, but the node's own processes and anything on its host network could. Hence the unit at boot.
- [40109411614](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/40109411614): with the node closed at boot, it never came back Ready. The kubelet dials the API server by the control plane's name, and only Docker's resolver answered for it. That was true after every `close`: a kubelet that had to dial again would have found nothing. Hence the two names in the hosts file. The same run lost the gateway's one controller with the node. The proxy left on the other worker learned of no endpoint change and kept sending a share of the requests to a model server that was gone: 503 for 34 of 184 requests, to the end of the window. In the first run the controller had been on the worker that stayed. Hence two controllers.
- [40158438634](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/40158438634): all 24 checks passed.

| In run 40158438634 | Measured |
|---|---|
| The API server saw the lost worker not ready | 51 s after it was killed |
| A model nobody signed, while the worker was lost | refused 87 of 87 times |
| The signed model, while the worker was lost | refused 4 of 87 times, between 11 s and 48 s after the loss |
| Requests through the gateway, the four minutes from the loss | 250 of 258 answered; 8 not, the last 44.8 s after the loss; the longest wait between two answers 53.8 s |
| The worker back, and the boundary on it | ready 2 s after it was started; no outside name resolved by the node or by a pod with the node's resolver, nothing opened to 1.1.1.1 |
| A worker drained under the same traffic | drained in 62 s; 320 of 320 requests answered, the longest wait between two answers 1.5 s; admission never stopped, 107 tries each way |

The first run, with one gateway controller on the worker that stayed, measured the same: 8 of 258 not answered, the longest wait 53.3 s, the signed model refused 4 of 87 times.

**What two replicas buy, and what they do not.** A drain is a non-event: the budgets let one replica go at a time, the model server finishes the answer it is writing before it stops (its `preStop` wait, from the game day's rollout case, `manifests/inference/llama.yaml`), and every request is answered. A crash is not. For about as long as the API server takes to see the node gone, 51 s here, the lost node's pods stay in their Services, and a share of every new connection goes to a pod that no longer exists. The gateway's proxy, the model server and Kyverno's webhook each lose that share. Admission fails closed through it: what it could not check, it refused. That window is the cluster's node lifecycle, not the application's. What shortens it is in the callers, measured below.

## Connect fast, read slow, 2026-10-25

Three things lose a share of the agent's calls until the API server sees a lost node, and each is fixed where it lives.

- **The gateway's way to a model server.** A policy per model backend (`manifests/gateway/route.yaml`): a connection gives up after one second, one failed connection or 5xx takes the endpoint out of the rotation for thirty seconds, and the route sends a request that got 503 once more, to another server. Static check `gateway` holds all three, two plants.
- **The agent's way to the gateway.** `evals/harness.py` gives a connection two seconds and an answer its ten minutes, and asks again a call that never connected, which sent nothing. urllib's one timeout had covered both: a connection to a lost node's gateway pod would have waited the whole ten minutes.
- **The agent's name lookup.** With a lookup before every connection, a query that met the CoreDNS pod of the lost node waited five seconds, the resolver's timeout, each time [40164107573](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/40164107573). A Service's address does not move when its pods or nodes do: the harness looks the gateway up once.

The drill's client makes its calls the way the harness does.

| A worker killed under traffic | [40158438634](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/40158438634), before | [40161854348](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/40161854348), connect fast | [40164107573](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/40164107573), lookups timed | [40165123171](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/40165123171), one lookup |
|---|---|---|---|---|
| Requests answered, the four minutes from the loss | 250 of 258 | 258 of 259 | 254 of 256 | **274 of 274** |
| The longest wait between two answers | 53.8 s | 48.3 s | 50.8 s | **9.1 s** |
| Calls asked again after a connection never made | | 8 | 10 | 21 |
| The longest name lookup | | | 5.0 s | 0.0 s |

The node is still lost for as long as the cluster takes to see it, 52 s in the last run. The agent no longer waits for that.

## On AWS, 2026-10-25

[40161497976](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/40161497976), the first with two nodes, failed its evals on two gates that read one gateway proxy's count: 72 of the 157 requests the agent asked, 43,737 of 92,931 tokens. Each proxy counts what it answered; `scripts/evals.sh` reads every proxy's now. The steps after the evals did not run, the drill among them, and nothing was left behind.

[40168111062](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/40168111062), with every change above: every check passed, nothing was left of it or of any earlier run, about $0.56 for 0.90 h with two m7i.xlarge nodes.

| On AWS, run 40168111062 | Measured |
|---|---|
| A node's instance terminated under traffic | the API server saw the node not ready 1 s later |
| A model nobody signed, while the node was lost | refused 36 of 36 times |
| Requests through the gateway, the four minutes from the loss | 320 of 320 answered, the longest wait between two answers 1.1 s, no call asked again |
| The node the node group launched in its place | ready 234 s after the loss; no outside name resolved with its resolver, nothing opened to 1.1.1.1 |
| That node drained under the same traffic | drained in 62 s; 320 of 320 answered, the longest wait 1.1 s; admission never stopped, 37 tries each way |

A terminated instance is not a crash. EC2 shuts it down, the node leaves the cluster within a second, and nothing is left pointing at it: the agent never noticed. The case this record was built for, a node that stops answering and stays in the cluster until its grace period runs out, is kind's daily one. Its equivalent on AWS, a node whose instance is still running but cut off from the network, needs a fault injected into the network, and this run does not inject one.

## On ubuntu-26.04, 2026-11-08

`ubuntu-latest` became Ubuntu 26.04 for this repository between run [42367418453](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42367418453) (2026-11-07, 24.04) and [42447680406](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42447680406) (2026-11-08). On 26.04 the drill ran to its end in ten runs on main, from [42450051615](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42450051615) to [42492359247](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42492359247), and five failed in step 2: a replica of the gateway's proxy, of its controller or of Kyverno's admission controller was ready on the worker that stayed and nowhere else. The model server, which needs no Service, was spread again every time.

- **What the five had in common.** kube-proxy on the worker that came back had restarted 7 to 9 times. Its last stop, in branch run [42499363556](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42499363556): `fsnotify watcher init: too many open files`. In branch run [42499383693](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42499383693), when step 2 looked, kube-proxy there was in Error after 6 restarts, and the gateway's proxy on that node failed its startup probe with 500: with no kube-proxy, nothing on the node reaches a Service, and the proxy reaches its controller through one.
- **Why.** Every process of every kind node is root on the host, and they share root's inotify instances. The 26.04 host had the kernel's own limits, 128 instances and 129232 watches ([42502092301](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42502092301) printed them), not the 1280 and 655360 GitHub's Ubuntu image writes to `/etc/sysctl.conf` for kind's known issue: on 26.04 nothing reads that file at boot, since Ubuntu dropped the `/etc/sysctl.d/99-sysctl.conf` link to it ([actions/runner-images#15108](https://github.com/actions/runner-images/issues/15108), open, confirmed by the image's maintainers on 2026-10-27). A node started again starts all its pods at once, and kube-proxy, which watches its configuration file, found no instance free until others had let theirs go.
- **The fix.** `scripts/kind-host.sh` raises both limits to those values before every kind cluster CI makes (`e2e.yml`, `nodeloss.yml`) and in `make up`, reads them back, and fails when they did not take.
- **The check that was weak.** Step 2's spread checks saw this in five runs of ten. In the others, and in 42499363556, where kube-proxy restarted 4 times, the replicas were ready on both nodes again before the deadline, and every check passed. Step 2 now also holds the node's own networking: on kind, each DaemonSet pod in kube-system on the node that came back restarted once, for the node's start, and no more. With the host's own limits, branch run [42502094507](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/42502094507) (the fix's commit without its step): "kube-proxy-ht57d restarted 5 times since the loss", last stop "too many open files", and every other check passed. With the fix, 42502092301: every check passed, kube-proxy and kindnet started once.

## The node's own networking, on both, 2026-12-02

Step 2 of the drill asked whether the node that came back started its own networking once and kept it, and asked on kind alone, where kube-proxy once failed to start on the node that came back (the ubuntu-26.04 section above). On AWS the comment in `tests/e2e/nodeloss.sh` said no run had had the check. It does now, and the rule is one file, `tests/e2e/nodeloss-networking.sh`, that the drill asks on both:

| | kind | AWS |
|---|---|---|
| What comes back | the same container, with its pods | a new instance, with new pods |
| The pods judged | every DaemonSet pod of the node, and kube-proxy and kindnet must be there | kube-proxy and aws-node, which must be there |
| Baseline | the restarts each had before the loss | zero |
| Allowed since | one more, which a started-again node makes for each container | none |
| Ready | not asked | asked; the drill waits up to two minutes for the pods to be there and Ready, then reads their restarts |

A pod that has restarted on an instance minutes old has crashed, and a node whose aws-node is not Ready is closed only because nothing on it can reach anything. On AWS the node's other DaemonSet pods (the EBS driver's, say) are measured and not judged: the question is the network's, and a flaky driver is another one. On kind every DaemonSet pod is still judged, as it was.

**Shown refusing.** Static check `nodeloss` runs the rule on lines made up for it, 14 cases and 11 plants (`tests/static/plants.tsv`): aws-node restarted once on a new instance, kube-proxy restarted three times, aws-node not Ready, no aws-node pod (a pod named aws-node-termination-handler is not one), a baseline taken from a pod of the same name on the lost node, a count that is no number, kind's one allowed restart and its second, a third DaemonSet pod on kind that crashes, no kindnet pod, a mode the rule has no line for, and a drill that asks on kind alone or asks the wrong rule.

Seen on a real node, on kind, 2026-12-02: the drill on the pull request's head ([46918205876](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/46918205876), 2c2c613) passed 25 of 25 checks, the node that came back with kindnet and kube-proxy at one restart each. The same drill with kind given AWS's allowance of none, on a branch that was never merged (fe95a20), failed [46918219033](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/46918219033) on that check alone, 24 of 25 passing, naming kindnet-czjzb and kube-proxy-fjcgk, each restarted once since the loss, with the last line of what each logged before it stopped.

Seen on AWS, 2026-12-03: the first AWS run with the check, by hand from main at a09544a with `ha: true` ([47166029051](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/47166029051)), passed it. The node group's new instance was ready 233 s after the loss, and its kube-proxy and aws-node were Ready with no restart; the EBS driver's pod and the Pod Identity agent's, which the check measures and does not judge, had none either. No check of the run failed, nothing was left behind, and the run cost about $0.74 for 1.19 h (its cost table).

**What this does not claim.** One AWS run has asked, and the zero stood in it: that is a measurement, not a guarantee for the next node EKS launches. The allowance stays at none. If a later run's new instance restarts aws-node once as it starts, the check will say so by name and by count, and the record will say what that run measured before the allowance moves.

## Consequences

- One more job in the daily e2e, about 30 minutes on a runner with three kind nodes.
- On AWS, an `ha` run pays for a second m7i.xlarge for the whole run, about $0.20 an hour, and for the minutes the node group takes to replace the one it loses.
- Every kind cluster here now carries the unit and the two hosts entries, whether or not a node is ever restarted.
- Every kind cluster CI makes first raises two of its host's inotify limits (`scripts/kind-host.sh`), whatever the runner image says it set.
- CoreDNS keeps its own two replicas, wherever the scheduler puts them; the drill records where they ran.
- The control plane is not tested here: kind's is one container, and EKS's is AWS's.

## Alternatives

- **Disruption budgets alone.** They make a drain safe and do nothing for a crash, which ignores them.
- **A shorter node-monitor grace period.** A flag on the control plane. EKS does not expose it, and on kind it makes a slow node flap and evict what it runs.
- **Three replicas of each.** Losing one node of two already leaves one of each; a third replica buys a second loss, which a two-node cluster cannot survive anyway.

## How to explain this to a customer

We take a server away while the assistant is working, the way a crash would, and the way your maintenance window would. In a crash, for the less than a minute your cluster takes to notice, a few requests fail, and anything that should be refused still is. In maintenance, nothing fails at all. And the server that comes back comes back inside the same closed network. We run it every day, and we publish the seconds.
