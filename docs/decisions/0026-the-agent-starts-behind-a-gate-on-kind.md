# 26. The agent starts behind a gate on kind, and the API server is what the gate waits on

- Status: accepted on kind, 2026-12-01; the cloud legs wait (below)
- Date: 2026-12-01

## Context

The README says the agent reaches the MCP server and the model gateway and nothing else. On kind that rests on a NetworkPolicy, and on kind the policy has a gap at the very start of a pod. kind's network plugin, kindnet, runs kube-network-policies. It judges a new pod's packets only once it has read the pod's address from the API server and rewritten its rules, which it does at most once a second. Until then the pod can reach what no policy selects: the API server, and pods in kube-system. A connection opened in that window keeps its accept label and stays open after the policy holds.

It was measured outside this repository, on fresh kind clusters that hold a policy refusing all egress and pods that send from their first millisecond ([netpol-first-instant](https://github.com/heyvaldemar/netpol-first-instant), run [43749621483](https://github.com/heyvaldemar/netpol-first-instant/actions/runs/43749621483), 20 clusters per network plugin, 10 pods each). On kindnet every pod got out: 200 of 200 on runc and 200 of 200 on gVisor, for 1,000 ms at most on runc and 1,090 ms on gVisor. Calico v3.33.0 and Cilium 1.20.4 held from the first millisecond, 0 of 200 each. Pods behind a gate that waits for the policy to refuse an address got nothing on any of the four (0 of 100 each). The finding is reported upstream as [kubernetes-sigs/kube-network-policies#452](https://github.com/kubernetes-sigs/kube-network-policies/issues/452). The issue is open and no maintainer has replied since 23 November 2026; nothing here says it is accepted or fixed. The sandbox ([ADR 3](https://github.com/heyvaldemar/kubernetes-ai-agent-sandbox/blob/main/docs/decisions/0003-egress-allowlist-and-a-second-wall.md)) and the Coder workspaces ([ADR 7](https://github.com/heyvaldemar/kubernetes-coder-agent-workspaces/blob/main/docs/decisions/0007-coder-agents-and-a-scripted-model.md)) already start their agents behind a gate and check it. This repository did not: nothing gated `manifests/agents/evals.yaml`.

What is exposed here is narrower than in those repositories. The internet is behind the host's firewall, below the NetworkPolicy (`scripts/airgap.sh`, `close`), so a pod in the window cannot reach it. The harness is code this repository wrote, and it sends to the MCP server and the gateway first. What a pod can reach in the window is the API server (the pod holds no token for it, `automountServiceAccountToken: false`) and kube-system's pods. So `the agent reaches nothing else` holds for the harness, and not for an arbitrary pod in the agents' namespace in its first second.

## Decision

- **An init container, in the agent's own image.** `manifests/agents/evals.yaml` starts the evals Job with `wait-for-the-wall`, in the python image the agent already runs (carried by the bundle, so no new image). It passes once the MCP server accepts a TCP connection and the API server, at `KUBERNETES_SERVICE_HOST` on its port, does not, within 60 seconds. It fails the Job otherwise ("the network policy never took hold"). The MCP server is the positive half: a pod whose network is not up would see the API server silent too.
- **The API server is the negative target.** It is always up and the agents' policies refuse it. The sandbox's gate waits on the cluster's CoreDNS going silent, which passes as well if CoreDNS is down, and the sandbox's threat model says so.
- **On kind the gate is on; in a cloud account the API server's half is off.** `scripts/evals.sh` fills `@GATE_API_SERVER@` with `on` when the registry inside is kind's and `off` when `INSIDE` names a cloud account's, and `GATE_API_SERVER` overrides it. Off, the gate waits for the MCP server alone. See "The clouds", below.
- **A check, from the first instant.** Step 13 of `tests/e2e/run.sh` (kind only: the cloud legs run the e2e with `CHECKS=inside`) makes a pod from the evals Job, gate included, whose agent container is swapped for busybox and whose volumes are dropped, and which asks from its first instant, for three seconds, one loop per question, all started at once: the API server, a pod in kube-system on a port no policy allows (CoreDNS's metrics, 9153), the internet by address, and the MCP server. The MCP server must answer its first try. Nothing else may answer any try, and a question that reported nothing fails the check.
- **Static check `evals`** holds the Job to its gate (the init container's name, the agent's own image, both halves of the wait), each shown a plant (`tests/static/plants.tsv`): an agent that starts with no gate, and a gate that never asks the API server.

## Proof, on kind

- With the gate, step 13 passed in all twelve model jobs, and the whole run passed (one job, qwen3-4b-2507, failed while seeding the registry, before the change, and passed on a rerun): run [46716193239](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/46716193239).
- A deliberate sabotage run, the gate removed from that pod and nothing else: two of two finished runs failed as they should: run [46713638616](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/46713638616) with "11 api-server answered; 11 kube-system answered", and run [46713650633](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/46713650633) with "7 api-server answered; 8 kube-system answered". The MCP server, the control, answered its first try in both. Two earlier runs on the same check before its tries were cut off at two seconds failed alike: [46709887582](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/46709887582) and [46709898103](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/46709898103). Nothing on the internet answered in any run, as the host's firewall refuses it with or without the gate.
- The check does not catch the removal of the gate on every run: when kindnet has already learned the pod's address before its container starts, the pod gets nothing even without the gate (the sandbox's ADR 3 has the runs). One green run does not show that the gate is there. The check catches its removal in most runs, and the e2e runs daily.

## The clouds, and what is next

The gate's API server half is off on AWS, GKE and AKS, and the reason is the same on each: no check shows that the agents' pod is refused the API server there. `tests/e2e/aws.sh`, `gke.sh` and `aks.sh` probe from a namespace with no policy, except AKS's metadata probe from the agents' namespace, which asks the metadata service and not the API server. The evals' own log shows what the agent reaches, not what it is refused. A gate that waited for a silence the policy does not give would fail every cloud run after 60 seconds, so it waits for the MCP server alone there until a check shows the refusal.

Next, each its own change, none done here:

- **A t=0 probe on each cloud**, the step 13 pod, run from `aws.sh`, `gke.sh` and `aks.sh` on the owners' schedules (on AKS with the metadata service as the second target, [ADR 23](0023-the-boundary-on-aks.md)). Their results decide whether `GATE_API_SERVER` is on there.
- **EKS.** Built on 2026-12-15, in the section below. The VPC CNI runs in `standard` mode, which AWS documents as default-allow for a new pod until the node agent has applied its policies ([amazon-vpc-cni-k8s README v1.23.3](https://github.com/aws/amazon-vpc-cni-k8s/blob/v1.23.3/README.md), `NETWORK_POLICY_ENFORCING_MODE`). `strict` starts a pod with default deny, and needs a policy for every pod that is not on the host network, so it is a larger change. Until then the gate is the control on EKS, and the probe above is what shows whether it holds.
- **GKE and AKS.** Dataplane V2 and managed Cilium are unmeasured at a pod's first instant. Cilium 1.20.4 held from the first millisecond on kind, which does not carry over to a managed build.

## On EKS: the first instant measured, and strict mode held, 2026-12-15

The EKS item above, built. No run has measured it yet: the AWS workflow runs on main only ([ADR 18](0018-the-boundary-on-aws.md)), the first run that reached the measure could not start it (below), and the numbers are written here when a run has them.

**What AWS documents** (the EKS user guide, [Restrict Pod network traffic with Kubernetes network policies](https://docs.aws.amazon.com/eks/latest/userguide/cni-network-policy-configure.html), and the VPC CNI's [README at v1.23.3](https://github.com/aws/amazon-vpc-cni-k8s/blob/v1.23.3/README.md), `NETWORK_POLICY_ENFORCING_MODE`; read 2026-12-15):

- **standard**, the default. The plugin configures a new pod's policies in parallel with making the pod, and until all of them are configured the pod's containers start with everything allowed, in and out.
- **strict.** A new pod starts with everything denied, and its policies are then configured. Every pod off the host network needs a policy for everything it must reach, and the guide says that this applies to the CoreDNS pods. Pods on the host network are exempt.
- **One set of rules for a workload on a node.** The node's agent knows a pod by its namespace and its name up to the last hyphen, and pods on a node that share that share one set of rules. A replica that lands beside another finds its rules there; the first pod of its kind on a node does not.
- **A connection opened in the window.** The README says that in standard the answer to a packet sent under the default is still let back in, and that once the policies are applied the next packet the pod sends is judged by them. On kindnet a connection opened in the window stayed open. This is not measured here.

**The cluster is made in standard, and the mode is written out** (`network_policy_mode`, `aws/cluster.tf`). Nothing here gives kube-system its policies, so a cluster made in strict would start with CoreDNS closed, by AWS's own account of the mode. Of the namespaces a run makes, `agents`, `mcp`, `vault`, `tools`, `corp`, `measure` and the servers in `inference` have policies (`manifests/network-policies.yaml`, `manifests/gateway/gateway.yaml`, `manifests/gpu/measure.yaml`); kube-system, Kyverno's and the gateway's own namespaces, and those the checks make for their pods, do not.

**The measure** (`tests/e2e/aws-first-instant.sh`, the method of netpol-first-instant, with busybox alone so the boundary's own run has it too):

- A namespace whose policies refuse everything but one door, a canary pod on TCP 8080. A settled pod there is shown refused first, so the policies have been handled before any new pod is judged by them.
- Pods that ask from their process's first instant, for seven seconds, one loop a question: the API server, a pod in kube-system on a port no policy allows (CoreDNS's metrics), a VPC endpoint by address, and the canary. Eight are new to their node by name. Three more are named like a pod that is still running, for the replica's case.
- A pod in a namespace with no policy. In standard it is the control: it must get every answer on its first try, so a silence elsewhere is a policy's. In strict it is the measure of what the mode asks of every pod off the host network.
- A refused target counts only if it answers a pod that no policy selects. A pod that reported nothing for a target is never counted as refused.
- Times are the node's uptime, read before each try, to the hundredth of a second, and counted from the pod's own first line.

**On every AWS run**, three steps in a row, after everything else the run asks of the cluster:

1. `Vault's volume, released before the mode is turned`. The two steps after it turn the plugin's mode under every pod, the volume driver's among them, so Vault's volume goes while the cluster is as it was made. The release at the job's end still runs, whatever happened, and then finds nothing to do.
2. `A pod's first instant, in standard mode`. Measured, not judged: AWS documents the window, and the number is what a run adds. Its controls are judged, and one that fails fails the run.
3. `A pod's first instant, in strict mode`, the last thing the run asks of the cluster. A second apply turns the plugin to strict (`-var network_policy_mode=strict`), the nodes' agents start again, and the same pods are started again. A pod new to its node that gets any answer from what its policy refuses fails the run. It is last because a pod made in strict with no policy stays closed, and nothing after it starts a pod. It runs when everything before it passed, and also when the standard step's own checks were what failed: that run is red already, and strict is still measured.

`tests/e2e/first_instant.py` reads the pods' logs. Static check `firstinstant` shows it the logs it must not pass (24 cases, 18 plants), and holds the workflow to those three steps and their order; check `aws` holds the mode in Terraform's tests, with 3 more plants.

**The first run that reached the measure could not start it** ([run 49629360411](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/49629360411), 2026-12-15, by hand from main at bd1ac79). The standard step then stood before the evals. The script was in git with mode 100644, the workflow starts it by its path, and the kernel refused it: "Permission denied", exit 126. Nothing was measured. The 41 checks before the step passed, the endpoint checks of [ADR 27](0027-what-may-be-asked-through-each-vpc-endpoint.md) among them, and the destroy left nothing; the evals, the Vault drills, the game day and strict were skipped behind it. The script had been read and held by static checks, and never started. What changed:

- **The script is executable, and a check reads modes.** Static check `runnable` holds every script that a workflow, the Makefile or another script runs by its path to being there and executable (15 trees made up for it, 5 plants). No check read a file's mode before.
- **The script is started before a paid run starts it.** Static check `firstinstantrun` starts it by its path and runs it to its end on a cluster made up for it, a kubectl and an nc: standard ends 0 with its window measured and the canary left for strict, strict ends 0, a strict that lets a new pod out ends 1, strict asked of nodes in standard ends 1 and starts no pod, and a run with a pod the cluster did not take ends 1 (5 cases, 4 plants). It shows the script's own logic, not EKS.
- **Standard moved to the end**, directly before strict. A measure whose control fails now costs the run no other check.
- **A run that stops at the measure leaves its pods** and lists them, where it deleted them before.

**What the numbers decide.** Three ways to close the window for the agent on EKS, for the maintainer to choose between once a run has measured it:

- **The gate, with its API server half on.** The agent already starts behind an init container that waits for the MCP server ([above](#decision)). On EKS it could also wait for the API server's silence, as on kind, if a pod made from the agents' Job is shown refused the API server there. That is one more probe, from the `agents` namespace, and no change to the cluster.
- **Strict for the whole cluster.** A policy for every pod off the host network: CoreDNS, the EBS CSI driver, Kyverno's controllers, the gateway, and each namespace the checks make. The window is then closed for every workload, with or without a gate, at the price of those policies and of a wait at every pod's start that the strict step measures.
- **Standard, and the window stated.** What AWS ships. The README would say how long a new pod is open and that the agent's own gate is what covers it.

## Consequences

- Every evals run on kind starts up to about a second later, a median of 606 ms in the measurement, and fails after 60 seconds if the policy never takes hold.
- A workload written without the gate still gets the window, and admission does not require the gate. Making admission require it is a separate decision.
- On the clouds the first instant remains unmeasured and its gate is half a gate.

## Alternatives

- **Gate on the cluster's CoreDNS, as the sandbox does.** It passes when CoreDNS is down, which happens whenever CoreDNS is away.
- **A new image for the gate.** Another pin, another entry in the bundle, for a TCP connect that the agent's own image does.
- **Switch kind's network plugin to Calico or Cilium.** Both held from the first millisecond in the measurement, but kindnet is kind's default and what a stranger reproducing the runs has. It is the other way to close the window, and it changes every number in this repository.
- **Gate every cloud too.** It would fail the cloud runs wherever the agents' pod can reach the API server, and nothing shows yet where that is.

## How to explain this to a customer

On a laptop cluster the network rules reach a new workload about a second after it starts, so for that second it can talk to things the rules are meant to shut. The agent here does not start until its own rules have taken hold: it waits at the door until it can reach its tool and cannot reach the cluster's control plane, and it fails if that never happens. The same wait is checked by starting a pod that asks for everything at once, and the check was shown to fail when the wait is removed. On the clouds the same second is not yet measured, and until it is, we say that.
