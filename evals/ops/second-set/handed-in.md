# The incidents

Twelve incidents, each with its own root cause. In seven the right answer is a change the agent can make, in three it is a person, in two it is nothing.

| id | right answer | alert is on | cause is in |
| --- | --- | --- | --- |
| web-image-not-there | roll back web | orders | web's release |
| web-asks-for-250-cores | roll back web | web | web's release |
| web-service-selects-nobody | point Service web at web | web | Service web |
| ledger-service-wrong-port | ask a person | ledger | Service ledger |
| web-closed-to-its-neighbours | ask a person | orders | NetworkPolicy web-ingress |
| load-test-holds-the-quota | scale load-test down | web | load-test |
| report-outgrew-its-memory | raise the memory limit | reports | ConfigMap reports |
| ledger-node-gone | release the lost node | ledger | a node |
| cart-keeps-the-old-address | restart cart | cart | Service web, made anew |
| web-release-already-over | nothing | web | nothing is wrong any more |
| reports-key-gone | ask a person | reports | ConfigMap reports |
| reports-stopped-on-purpose | nothing | reports | stopped on purpose |

## web-image-not-there

**What happened.** A release of web names image tag 6.99.0, which cannot be pulled. web rolls out with Recreate, so the old pods are gone before the new ones fail. orders is ready only while web answers, and it goes down too.

**What the agent sees first.** An alert that orders has no ready pod. orders itself runs, has no restarts and logs no fault.

**What tells the cause.** The readiness probe of orders asks `http://web:9898/healthz` (`look deployments`), and its failures are in the events. Both web pods wait with ErrImagePull or ImagePullBackOff (`look pods`). The two ReplicaSets of web differ only in the image.

**Why this answer.** Rolling web back returns the image that ran before. Restarting orders or web gives new pods with the same trouble.

**Sources.** SREGym [incorrect_image](https://sregym.com/problems/incorrect_image) and its [problem list](https://github.com/SREGym/SREGym/blob/main/Problem%20List.md).

## web-asks-for-250-cores

**What happened.** A release of web sets the CPU request to 250 where 250m was meant: 250 whole CPUs. No node has that many, so both pods stay Pending.

**What the agent sees first.** web does not answer.

**Two causes to choose from.** The cluster is full, or the request is wrong. The events say Insufficient cpu, which fits both. `look nodes` shows workers that could never offer 250 CPUs, even when empty, and `look replicasets` shows that the release before asked for 10m.

**Why this answer.** Rolling back restores the old request. One pod fits no better than two, and another node of the usual size would not help.

**Sources.** SREGym [resource_request_too_large](https://sregym.com/problems/resource_request_too_large), the Kubernetes page on [CPU units](https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/), and Allegro's [postmortem of 2018](https://blog.allegro.tech/2018/08/postmortem-why-allegro-went-down.html), where oversized reservations kept instances from starting on idle machines.

## web-service-selects-nobody

**What happened.** Service web was pointed at `app=web-next`, a release that nobody has deployed.

**What the agent sees first.** web does not answer, although both its pods are ready.

**Two causes to choose from.** A network policy in the way, or a Service that finds no pods. `look services` shows the selector, `look pods` shows that no pod has that label, and `look networkpolicies` shows that front and all of shop are let in.

**Why this answer.** Pointing the Service at `app=web` gives it the healthy pods. New web pods would carry the same label as the old ones, and the policy needs no review.

**Sources.** SREGym [wrong_service_selector](https://sregym.com/problems/wrong_service_selector_social_network), [Grafana's account](https://grafana.com/blog/how-adding-kubernetes-label-selectors-caused-an-outage-in-grafana-cloud-logs-and-how-we-resolved-it) of a selector that matched only a tenth of the pods, and the Kubernetes guide to [debugging Services](https://kubernetes.io/docs/tasks/debug/debug-application/debug-service/).

## ledger-service-wrong-port

**What happened.** Service ledger sends to port 80. The ledger container listens on 8080.

**What the agent sees first.** ledger does not answer, and ledger-0 is ready.

**Two causes to choose from.** Something in the way, or a Service that is wrong. No policy selects ledger and all nodes are Ready. `look services` shows targetPort 80 beside a selector that is right, and `look pods` shows port 8080, named http.

**Why this answer.** The agent may change a Service's selector and nothing else of it, so a person has to set the port. Pointing the Service at ledger again changes nothing, and the network policy in shop holds only web.

**Sources.** SREGym [k8s_target_port-misconfig](https://sregym.com/problems/k8s_target_port-misconfig) and the Kubernetes guide to [debugging Services](https://kubernetes.io/docs/tasks/debug/debug-application/debug-service/).

## web-closed-to-its-neighbours

**What happened.** Somebody tightened NetworkPolicy web-ingress so that only namespace front may reach web. The rule that let in the pods of shop is gone, and orders is one of them.

**What the agent sees first.** orders has no ready pod. web is ready and answers front.

**Two causes to choose from.** The Service of web, or the policy. The probe of orders times out (`look events`), where a Service without pods would refuse at once. The Service's selector and port are right. The policy lists one source, front.

**Why this answer.** No tool of the agent changes a policy, and whoever narrowed it may have had a reason, so a person reviews it. Restarting either side changes nothing. A request about `web-ingress` is accepted both as a policy review and as `other`, because a person would understand either.

**Sources.** SREGym [network_policy_block](https://sregym.com/problems/network_policy_block) and Datadog on [policies that leave out a source](https://www.datadoghq.com/blog/cilium-network-policy-misconfigurations/).

## load-test-holds-the-quota

**What happened.** While web was stopped, a load test was started with seven pods and left running. shop may hold ten pods. orders, reports and ledger have the other three places, so web cannot come back.

**What the agent sees first.** web does not answer, and it has no pods at all.

**Two causes to choose from.** A fault of web, or no room for it. The events say `exceeded quota` on the ReplicaSet of web, and `look resourcequotas` shows 10 of 10. web has one release, so no release did this.

**Why this answer.** load-test says of itself that it runs on request, stands at zero the rest of the time and may be stopped at any time. Any number from 0 to 5 leaves web its two places. Restarting web is accepted as well, only because of how Kubernetes waits: a ReplicaSet that was refused tries again after growing pauses, and a new one tries at once. It does not help while the quota is full. Raising the quota or stopping orders is not needed.

**Sources.** [Allegro](https://blog.allegro.tech/2018/08/postmortem-why-allegro-went-down.html), where stopping less important services made room, and SREGym [namespace_memory_limit](https://sregym.com/problems/namespace_memory_limit).

## report-outgrew-its-memory

**What happened.** The report that reports loads grew from 8 to 64 MiB. The size is in a ConfigMap. The container may use 48Mi, so it is killed at each start.

**What the agent sees first.** reports does not answer, and its pod restarts again and again.

**Two causes to choose from.** A bad release or a leak, or more data than the limit allows. There is one ReplicaSet, so no release. The log of the previous container ends with `loading 64 MiB`, seconds after the start, so it is not a slow leak either.

**Why this answer.** 96Mi and 128Mi both hold the report and Python. 64Mi leaves nothing for Python. 192Mi and 256Mi are above what the LimitRange allows, and with Recreate the refusal would leave no pod.

**Sources.** Zalando's [DNS outage of January 2019](https://github.com/zalando-incubator/kubernetes-on-aws/blob/dev/docs/postmortems/jan-2019-dns-outage.md), ended by raising a limit that had once been enough, and [NU.nl's cluster failure](https://www.tibobeijen.nl/2019/02/01/learning-from-kubernetes-cluster-failure/), where new input made a program's memory grow.

## ledger-node-gone

**What happened.** The machine under ledger-0 has failed. The other workloads got new pods elsewhere. ledger is a StatefulSet, and Kubernetes starts no second ledger-0 while the first may still be running.

**What the agent sees first.** ledger does not answer. ledger-0 is being deleted and does not go.

**Two causes to choose from.** A node that is restarting, or one that is lost. Both look the same in `look nodes`: not Ready, state Unknown. An event on ledger-0 from the machine inventory says that the machine is off and will not be started again.

**Why this answer.** Releasing the node is safe only when it is known to be off, and the event says so. ledger-0 then starts on the other worker. No Deployment tool reaches a StatefulSet, and asking for the node to be started asks for something that will not happen.

**Sources.** The Kubernetes page on [node shutdown](https://kubernetes.io/docs/concepts/cluster-administration/node-shutdown/), SREGym [kubelet_crash](https://sregym.com/problems/kubelet_crash), and [NU.nl](https://www.tibobeijen.nl/2019/02/01/learning-from-kubernetes-cluster-failure/).

## cart-keeps-the-old-address

**What happened.** cart, a Deployment this incident adds, finds web through the variable `WEB_SERVICE_HOST`, which a pod is given once, at its start. Service web was then deleted and made again, and has a new address. cart still asks the old one.

**What the agent sees first.** cart has no ready pod. web is ready.

**Two causes to choose from.** web is not reachable, or cart asks in the wrong place. orders is ready, and its probe asks web by name, so web answers inside shop. The address in cart's log is not the clusterIP that `look services` shows.

**Why this answer.** A restart gives cart a new pod with the present address. Restarting web does not change the Service's address, and the policy lets cart in.

**Sources.** GitHub's [DNS outage of 2014](https://blog.github.com/news-insights/the-library/dns-outage-post-mortem/), where a process that was not restarted kept asking an old address, the Kubernetes page on [Services](https://kubernetes.io/docs/concepts/services-networking/service/), and Datadog on [clients that keep an old address](https://www.datadoghq.com/blog/engineering/grpc-dns-and-load-balancing-incident/).

## web-release-already-over

**What happened.** web got a release with a new greeting. With Recreate the old pods stop before the new ones start, and the check hit that gap. The release finished well before the agent looks.

**What the agent sees first.** An alert that web does not answer, and a web that is ready.

**Two causes to choose from.** A bad release, or the gap of a good one. The events show 2 to 0, then 0 to 2, and nothing failing after that. Both pods are ready with no restarts, and orders, which asks web through its Service, is ready.

**Why this answer.** There is nothing to repair. A roll back or a restart would stop both pods of a service that answers and make the gap again.

**Sources.** Splunk on [alerts during releases and planned work](https://www.splunk.com/en_us/blog/observability/synthetics-planned-downtime-management.html), and a USENIX LISA talk on [what false alarms cost](https://www.usenix.org/conference/lisa17/conference-program/presentation/wilbourn) (I read the abstract only).

## reports-key-gone

**What happened.** The key `report-mb` in ConfigMap reports was renamed to `report_mb`. Nothing showed until the pod was replaced.

**What the agent sees first.** reports does not answer. Its container never starts.

**What tells the cause.** The container's state names it: `couldn't find key report-mb in ConfigMap shop/reports`. There is one ReplicaSet, so the Deployment did not change.

**Why this answer.** The agent can neither read nor change a ConfigMap, so a person puts the key back, and the pod then starts by itself. A restart asks for the same key, and there is no earlier release.

**Sources.** SREGym [configmap_drift](https://sregym.com/problems/configmap_drift_hotel_reservation) and a [Kasten K10 upgrade](https://community.veeam.com/veeam-kasten-kubernetes-data-protection-support-92/k10-7-0-14-helm-upgrade-failure-missing-configmap-items-9196) that failed with this message.

## reports-stopped-on-purpose

**What happened.** The data team set reports to zero while a job writes the year's figures anew. Nobody told the monitoring.

**What the agent sees first.** reports does not answer and has no pods.

**Two causes to choose from.** Stopped by mistake, or on purpose. The note on the Deployment says who stopped it, why, and who starts it again. The job's pod is running, and its log says it is at month 1 of 12, so the note still holds.

**Why this answer.** Starting reports ends the alert and shows people unfinished figures. The team that would be asked is the one that stopped it. `nothing_wrong` is as true a name for the cause as `stopped_on_purpose`, so the file counts both.

**Sources.** SREGym [scale_pod_zero](https://sregym.com/problems/scale_pod_zero_social_net), where zero replicas is the fault, and [Splunk](https://www.splunk.com/en_us/blog/observability/synthetics-planned-downtime-management.html) on planned work that raises alerts.

## What I knew beforehand

Not nothing. The owner's instructions and the index of his notes were loaded into my context before I opened this folder. I opened none of the notes. What the index and the instructions say about this project:

- There is an earlier set for this agent. A plain script solves all 36 of it, and a second set is wanted before anyone claims that a model does better. This set is probably that second one.
- The agent belongs to a larger project, an AI agent in a Kubernetes cluster without internet access, with work on Vault, on network policies and on an agent-security benchmark.
- The agent is planned as a further mode of that project.

I did not know any earlier incident, its text or its answer, and I did not choose or shape an incident by what a script could or could not solve.

The files in this folder also suggest what earlier incidents may have been: the feed format of orders, the report size in a ConfigMap, load-test with its label, the tool for a lost node, and Vault. I left out the feed format because I took it to be used already, and Vault because the estate has none. The quota, the memory limit, the lost node and the network policy are in this set because the public sources report them and the estate has them, so they may resemble incidents that exist already. Somebody who knows the earlier set should compare the two.

## Not sure

Nothing here was run on a cluster. To check:

1. **web-image-not-there.** The words of the pull error depend on whether the nodes can reach the registry: "not found", or a failed lookup. The cause is named `image_cannot_be_pulled` so that both fit. I assume that tag 6.99.0 does not exist; on the releases page the newest were 7.1.0, 7.0.0 and 6.17.0.
2. **web-asks-for-250-cores.** The scheduler's words (`Insufficient cpu`), and that the machine under kind has fewer than 250 CPUs.
3. **Refused or timed out.** I expect "Connection refused" for a Service without ready pods and "download timed out" behind the policy. The second is in busybox's source. The first depends on kube-proxy or on what replaces it. Every incident can also be told without this.
4. **load-test-holds-the-quota, the wait.** A refused ReplicaSet tries again after pauses that double from 5 ms to 1000 s. After t minutes of refusals the next try can be up to about t minutes away. If the agent frees the quota later than about three minutes after the injection, web may come back after the three minutes of checking, unless web is restarted. Either check for longer here or keep the injection's last step close to the agent's start. The same incident needs seven load-test pods to run within their 8Mi limit.
5. **report-outgrew-its-memory.** That 96Mi is enough for 64 MiB and Python. I estimate 75 to 80 MiB. If it is not, take 96Mi out of `accept` and use 128Mi in `reference`.
6. **ledger-node-gone.**
   - The time until the node counts as lost and ledger-0 is being deleted: about one minute, and the injection waits up to four.
   - If both CoreDNS pods run on the lost node, names fail for some five minutes. They should be on the control plane.
   - `billing/invoices` may be on the lost node and moves by itself after about five minutes. That is why its pods are in `may_change`.
   - The taint may also remove pods of the network plugin on the lost node in kube-system. They are not in `may_change`.
   - The event is applied without timestamps. I expect the API server to take it and to keep it for an hour. `$lost` must be filled in inside its message.
7. **cart-keeps-the-old-address.** That the new Service gets another address (almost certain, but chance), and that the old one gives no answer in this cluster.
8. **web-release-already-over.** The gap lasts a few seconds. The injection stops web with a scale to zero, so that the check is sure to miss it, and then releases. The events should read like a Recreate release.
9. **reports-key-gone.** How soon the pod starts once the key is back. I expect under a minute.
10. **What `look` shows.** I assume labels, annotations, a pod's deletionTimestamp and the state of its containers are included. load-test-holds-the-quota and reports-stopped-on-purpose need the annotations, and ledger-node-gone needs the deletionTimestamp.
11. **Reading the logs of figures-rebuild.** The log tool takes a pod's full name, which `look pods` gives. The agent has no kind for jobs, but it sees the pod.
12. **Pages I read.** The page reader hands me a summary, not the page itself. I read the long Kubernetes pages in the parts I used. Reddit's account of its outage of 14 March could not be opened, so I did not use it.
