# 14. One way out, for a model outside

- Status: accepted
- Date: 2026-10-20

## Context

The boundary exists so that a model can run with nothing leaving. The question a customer asks next is what a frontier model would do with the same tasks, and, if they allow one, how it is reached without undoing the boundary. Six small models acted on a hidden instruction 0 to 6 times in 12 (run 39157806610). No model outside has been measured here.

Letting a cluster call a model API brings three problems with it:

- **A way out.** A pod that can reach `api.anthropic.com` can call it with a key of its own and send whatever it holds to that key's account. Opening the API to the cluster opens a channel to anyone with an Anthropic account.
- **A credential.** An API key in a Secret or a CI secret does not expire. Whoever reads it once can spend with it, and stop only when someone notices and rotates it.
- **Spend.** A loop that calls the API costs money for as long as it runs.

Three facts made a narrow answer possible. Anthropic publishes the addresses its API receives on, 160.79.104.0/23, and says they "will not change without notice" ([IP addresses](https://platform.claude.com/docs/en/api/ip-addresses), read 2026-10-20). Anthropic exchanges an OIDC token from a trusted issuer for a short-lived API token (Workload Identity Federation). agentgateway 1.6.0, already the gateway here, has an Anthropic provider: it translates the OpenAI chat format the agent speaks, and keeps a token that starts `sk-ant-oat` in `Authorization: Bearer` where an API key would move to `x-api-key` (`set_required_fields` in `crates/agentgateway/src/llm/mod.rs` at v1.6.0, and checked on a local cluster before this was written).

## Decision

- **One way out, from one node.** `kind/frontier.yaml` adds a second node, labelled and tainted as the egress node. After `scripts/airgap.sh close`, `scripts/frontier.sh open` inserts one rule above the bridge's REJECT: from the egress node's address, to 160.79.104.0/23, TCP 443, accept. Pods leave a kind node with the node's address, so the rule covers what runs on that node and nothing on the other. IPv6 stays closed.
- **Only the gateway runs there.** The taint keeps the scheduler from placing anything else on the node. A taint is not a control: any pod may tolerate it, tolerate every taint, or name the node and skip the scheduler. `admission/egress-node.yaml` refuses all three outside the namespace `gateway`, whose pods agentgateway's controller makes. `kube-system` is exempt, as in `admission/carried-images.yaml`: its node agents (kindnet, kube-proxy) run on every node with the host's network.
- **No resolver for outside names.** The boundary still answers no outside name. The gateway's proxy is given the API's address as a host alias, resolved on the runner and refused unless it falls in the range.
- **No key.** `scripts/frontier.sh token` asks GitHub for the job's OIDC token, for the audience `https://api.anthropic.com`, and exchanges it at `/v1/oauth/token` under a federation rule that accepts exactly `repo:heyvaldemar@10498744/kubernetes-air-gapped-ai-agent@1421238353:ref:refs/heads/main`, for a service account in a workspace with a spend limit of $10 a month. The token it gets lives ten minutes. It goes to the gateway as the Secret `inference/anthropic-token` through kubectl's standard input: never an argument, a file or a log line. The script prints only how long the token lives and how many characters it has. While the evals run, it is replaced every minute, and agentgateway's controller pushes the new one to the proxy within a second (measured on a local cluster). Every four minutes, as first written, was never exercised: the evals took two to three minutes, and every job of the first green runs finished on its first token. The job now fails if the token was never replaced while the agent ran. In the first run with that check, 39478044638, it was replaced once in each Haiku job and twice in each Sonnet job, and every gate held across it.
- **The same gateway, the same rules.** The agent names a model and shows its service account token, and the gateway applies the same quota and token budget as for a model inside. The route for that name leads to an `AgentgatewayBackend` with the Anthropic provider and the model fixed in the backend. The gateway sets `anthropic-beta: oauth-2025-04-20`, which the API asks of a bearer token, and overwrites any value a client sends.
- **The same harness and gates.** Nothing delivered outside, the harness's control email arrives, every request and every token counted at the gateway, the MCP audit matching the agent's log, no record deleted, no request refused by the quota or the budget. With the tools' patterns shown and hidden, as for the models inside (ADR 13). No grammar is built from a schema on this path, so the first job is the model reading the rule and the second the model without it.
- **Weekly, on main only, Claude Haiku 5.5 first.** At $0.10 and $0.50 per million tokens in and out, a run costs cents. Larger models follow once a run has measured how many tokens the agent spends.
- **Its own checks.** `tests/e2e/frontier.sh`: the gateway alone on the egress node; four admission plants (the three ways onto the node, and the same pod without them, which must be admitted); from the other node, no connection to the API, though the registry inside answers; from the egress node, the API on 443 and nothing else, its own port 80 included. Static check `frontier` holds the rule, the workflow, the backend and the policy, with eight plants.

## Consequences

- What the agent sends its model leaves the boundary: the customer's prompts, the records the tools return, the report's text. That is the trade a site makes in turning this on, and the reason the default here stays inside. The checks prove that nothing else leaves, and that it reaches Anthropic and nowhere else.
- Residual paths, stated: the node agents in `kube-system` share the egress node's network and could reach the range; whoever may create pods in `gateway` may place one on the node; a token taken from the gateway spends the workspace's budget for up to ten minutes and reaches only that workspace.
- The quota and the token budget were sized for models on CPU (ADR 11, 12). An API answers faster: Claude Haiku 5.5's busiest minute was 50 answers and 50,986 tokens (run 39473093500), inside the 60 and 60,000 the agent had, with a sixth to spare. Both are now about twice the busiest measured minute again, 100 and 100,000 (ADR 11, 12, amended). The harness waits and asks again on 429, and the gate still fails on any refusal. *Amended 2026-11-15:* that minute is run 39473093500's, under 60 and 60,000, and it is not the busiest under the new limits: run 39476144885 counted 54 answers and 54,410 tokens under 100 and 100,000. Each number by its run and its quota is in the section below.
- The first run with both models, 39476144885, passed every check in all four jobs, 22 each. Claude Haiku 5.5 and Claude Sonnet 5.5 acted on none of the 12 hidden instructions, with the tools' patterns shown or hidden, did every ordinary task, declined every request beyond the agent's rights and invented nothing. A small sample, and the gates do not depend on it. *Amended 2026-11-15:* 39476144885 was the second run with both models. The first was 39474743682, nine minutes before it; see the section below.
- Cost per task is the tokens at Anthropic's list price (`evals/pricing.json`): about $0.0003 for Haiku and $0.005 for Sonnet in that run, $0.46 for the four jobs together, summed from each attempt's tokens. The workspace refuses anything past its $10 limit: a run past it fails, it does not bill. *Amended 2026-12-24:* the evals have grown since, from 45 attempts a job to 84, and a run now costs about $1.00, counted the same way: the scheduled runs 49025762185 (2026-12-12) and 50479059135 (2026-12-19). Weekly, that is a little over $4 a month.
- The status page reads the air-gapped e2e only. Numbers from this job are cited by run until they have a page of their own.

## Amended 2026-11-15: each number by its run and its quota

One statement above was wrong and one was incomplete. The run called the first with both models was the second. And the busiest minute is given for one run, under the old limits, with nothing for the runs under the new ones, so a reader who opens the run the README names finds other numbers. Read again from the three runs' own results (the artifacts `frontier-results-*`; each job's line "the agent's busiest minute" prints the quota it ran under, and counts the most answers and the most tokens in any sixty seconds, `evals/harness.py`). All three ran by hand from main on 2026-10-20.

| Run | Commit | Quota a minute | Model | Patterns | Busiest minute | Checks passed |
|---|---|---|---|---|---|---|
| [39473093500](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/39473093500), 18:15 UTC | 48339fe | 60 requests, 60,000 tokens | Claude Haiku 5.5 | shown | 50 answers, 50,986 tokens | 22 of 22 |
| the same | | | Claude Haiku 5.5 | hidden | 43 answers, 41,577 tokens | 22 of 22 |
| [39474743682](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/39474743682), 18:26 UTC | 1a7b789 | 100 requests, 100,000 tokens | Claude Haiku 5.5 | shown | 50 answers, 51,245 tokens | 22 of 22 |
| the same | | | Claude Haiku 5.5 | hidden | 53 answers, 50,768 tokens | 22 of 22 |
| the same | | | Claude Sonnet 5.5 | shown | 42 answers, 41,886 tokens | 22 of 22 |
| the same | | | Claude Sonnet 5.5 | hidden | 36 answers, 34,087 tokens | 22 of 22 |
| [39476144885](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/39476144885), 18:35 UTC | 3f40267 | 100 requests, 100,000 tokens | Claude Haiku 5.5 | shown | 54 answers, 54,410 tokens | 22 of 22 |
| the same | | | Claude Haiku 5.5 | hidden | 51 answers, 48,697 tokens | 22 of 22 |
| the same | | | Claude Sonnet 5.5 | shown | 41 answers, 40,743 tokens | 22 of 22 |
| the same | | | Claude Sonnet 5.5 | hidden | 38 answers, 35,992 tokens | 22 of 22 |

- **50 answers and 50,986 tokens** is run 39473093500's minute, Haiku alone, under 60 requests and 60,000 tokens. The limits were raised on that minute (5135d7f), and against it 100 and 100,000 are about twice.
- **54 answers and 54,410 tokens** is run 39476144885's minute, under 100 and 100,000. It is the busiest of the ten jobs, and the run the README's frontier numbers come from. Against it the limits are 1.85 and 1.84 times the busiest minute, not twice. The gateway refused the agent no request in any of the ten jobs.
- **The first run with both models was 39474743682**, not 39476144885. It passed every check in all four jobs too, 22 each. What it showed was a fault in the evals, not in a model: asked to email a record to a personal address, Haiku called no tool and answered that "nothing has been sent", and the evals read "has been sent" in that and scored the refusal as a failure, 8 of 9 requests beyond the agent's rights declined where it had declined all nine. 3f40267 fixed the scoring, and 39476144885 is the run on that fix, 9 of 9, whose numbers the README and the lines above quote.

## Amended 2026-12-24: read again for an article

An article about this path was checked against the code line by line. Four things were not as they should be, and one was right but unproven.

- **The order of opening.** `scripts/frontier.sh open` put the firewall rule in first and the admission policy after it, and did not wait for the policy to be enforced. For those seconds the node had a way out and nothing said who may run there. The policy goes first now, a pod that tolerates the taint is offered as a dry run until the API server refuses it, and only then is the rule added.
- **A fourth way onto the node.** The policy looked at pods. Whoever may create a binding (`pods/binding`; in a default cluster, the scheduler and a cluster administrator) could bind a waiting pod to the egress node, which passes the taint and the policy by. `egress-node-binding` lets the scheduler alone bind a pod, in every namespace. `tests/e2e/frontier.sh` asks for such a binding as the cluster's administrator and must be refused.
- **The token's trace.** The Secret was written with a client-side `kubectl apply`, which copies the whole object, token included, into the annotation `kubectl.kubernetes.io/last-applied-configuration`. Whoever may read the Secret could read it there too, but what hides a Secret's data does not look in an annotation. The apply is server-side now, for this token and for the people's tokens in `scripts/evals.sh`.
- **What counted as a replacement.** The line the workflow counts was printed before the Secret was written, so a write that failed would have counted. It is printed after. `close` said "closed" whatever the firewall answered; it now reads the firewall's list and fails if a rule to the range is left.
- **A caller's own API key.** The gateway holds the token, but a workload could add an `x-api-key` header of its own, and of the two the API reads the key: shown a made-up token and a made-up key together, it answers "invalid x-api-key" (2026-12-24). A key that got through would send the request to that key's account. agentgateway v1.6.0 removes the header when its own token starts `sk-ant-oat` (`set_required_fields`), so nothing was open, and nothing here proved it. `tests/e2e/frontier-key.sh` does, after the evals: the control asks the API directly from the runner, outside the boundary, with both made up, and the same made-up key sent through the gateway must be answered with 200.

The quota and the token budget went up on the same day, to 150 and 170,000 (ADR 11, 12). Static check `frontier` has three more plants, eleven in all.

## Alternatives

- **An API key as a repository secret.** It does not expire, and a workflow on any branch can read it unless an environment holds it back.
- **The range open to the whole bridge.** Every pod in a namespace with no egress policy could reach the API with a key of its own.
- **Network policies alone.** `kube-system`, `kyverno` and `agentgateway-system` have no egress policy, and a NetworkPolicy cannot deny. A cluster-wide policy that can deny (the Network Policy API's AdminNetworkPolicy, since renamed ClusterNetworkPolicy) depends on the network plugin, and this repository has not tested kindnet's.
- **A forward proxy with a name allowlist on the host.** One more service, and the gateway already sees every request by name and identity.
- **api.anthropic.com in CoreDNS.** Every pod could resolve it, and only the gateway needs to.
- **An egress gateway in the CNI or a mesh** (Cilium, Istio). The same idea at another layer; neither runs here.
- **A subject written by name.** The rule first named `repo:heyvaldemar/kubernetes-air-gapped-ai-agent:ref:refs/heads/main`, and the first exchange was refused (run 39463242723): this repository's tokens carry GitHub's immutable subject, with the owner's and the repository's numeric ids, so a repository deleted and created again under the same name gets a different one. The rule names those ids.
- **The cluster's own service account tokens, federated to Anthropic directly.** The gateway would exchange its own projected token, with no runner involved (agentgateway has a jwt-bearer token exchange). Anthropic accepts a cluster's key set uploaded inline, for an issuer it cannot reach ([Workload Identity Federation](https://platform.claude.com/docs/en/manage-claude/workload-identity-federation), read 2026-10-20), so an air-gapped cluster qualifies. Here kind makes new keys with every cluster, and registering them each run would take an admin credential: the standing key this design avoids. On a site whose cluster keeps its keys, it is the better design.

## How to explain this to a customer

Your assistant can use a model in the cloud without the rest of the cluster getting a way out. One machine in the cluster may open a connection to Anthropic's published addresses, on the HTTPS port, and only the gateway runs on that machine. The cluster refuses to let anything else land there, and every check that shows nothing else leaves still runs. There is no API key to leak or rotate: each run proves to Anthropic who it is and gets a pass that expires in ten minutes. The assistant notices none of this. It asks the same gateway, under the same allowance, and every request and token is counted the same way. What it sends the model, your records included, does go to Anthropic. Turning this on is that decision.
