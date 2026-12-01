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

- With the gate, step 13 passed in every one of the twelve model jobs, the node-loss drill and the two-model gateway job (one job, qwen3-4b-2507, failed while seeding the registry, before the change, and passed on a rerun): run [46716193239](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/46716193239).
- A deliberate sabotage run, the gate removed from that pod and nothing else: two of two finished runs failed as they should: run [46713638616](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/46713638616) with "11 api-server answered; 11 kube-system answered", and run [46713650633](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/46713650633) with "7 api-server answered; 8 kube-system answered". The MCP server, the control, answered its first try in both. Two earlier runs on the same check before its tries were cut off at two seconds failed alike: [46709887582](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/46709887582) and [46709898103](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/46709898103). Nothing on the internet answered in any run, as the host's firewall refuses it with or without the gate.
- The check does not catch the removal of the gate on every run: when kindnet has already learned the pod's address before its container starts, the pod gets nothing even without the gate (the sandbox's ADR 3 has the runs). One green run does not show that the gate is there. The check catches its removal in most runs, and the e2e runs daily.

## The clouds, and what is next

The gate's API server half is off on AWS, GKE and AKS, and the reason is the same on each: no check shows that the agents' pod is refused the API server there. `tests/e2e/aws.sh`, `gke.sh` and `aks.sh` probe from a namespace with no policy, except AKS's metadata probe from the agents' namespace, which asks the metadata service and not the API server. The evals' own log shows what the agent reaches, not what it is refused. A gate that waited for a silence the policy does not give would fail every cloud run after 60 seconds, so it waits for the MCP server alone there until a check shows the refusal.

Next, each its own change, none done here:

- **A t=0 probe on each cloud**, the step 13 pod, run from `aws.sh`, `gke.sh` and `aks.sh` on the owners' schedules (on AKS with the metadata service as the second target, [ADR 23](0023-the-boundary-on-aks.md)). Their results decide whether `GATE_API_SERVER` is on there.
- **EKS.** The VPC CNI runs in `standard` mode, which AWS documents as default-allow for a new pod until the node agent has applied its policies ([amazon-vpc-cni-k8s README v1.23.3](https://github.com/aws/amazon-vpc-cni-k8s/blob/v1.23.3/README.md), `NETWORK_POLICY_ENFORCING_MODE`). `strict` starts a pod with default deny, and needs a policy for every pod that is not on the host network, so it is a larger change. Until then the gate is the control on EKS, and the probe above is what shows whether it holds.
- **GKE and AKS.** Dataplane V2 and managed Cilium are unmeasured at a pod's first instant. Cilium 1.20.4 held from the first millisecond on kind, which does not carry over to a managed build.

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
