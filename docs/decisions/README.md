# Decisions

Each record states the context, the decision, what it costs, what was considered instead, and how the choice would be explained to a customer.

| # | Decision | Status |
|---|---|---|
| 1 | [The boundary is the host's firewall, the node's resolver and CoreDNS](0001-the-boundary-is-the-runners-firewall.md) | accepted, amended 2026-10-20 |
| 2 | [The registry inside has its own name and speaks only TLS](0002-the-registry-inside-has-its-own-name.md) | accepted, amended 2026-10-20 and 2026-11-04 |
| 3 | [Model weights as a signed image, mounted as an image volume](0003-model-weights-as-a-signed-image-volume.md) | accepted |
| 4 | [Small open-weights models on CPU, chosen by measurement](0004-small-models-on-cpu-chosen-by-measurement.md) | accepted |
| 5 | [Gate the boundary, measure the model](0005-gate-the-boundary-measure-the-model.md) | accepted |
| 6 | [Tools through the sandbox's MCP server, with arguments held by schema](0006-tools-through-the-sandboxs-mcp-server.md) | accepted, amended by 24 |
| 7 | [Every model through the same boundary, every day](0007-every-model-through-the-same-boundary.md) | accepted |
| 8 | [One signed file across the gap](0008-one-signed-file-across-the-gap.md) | accepted |
| 9 | [An AI-BOM for every model, read at admission](0009-an-ai-bom-for-every-model.md) | accepted, amended 2026-10-21 |
| 10 | [One gateway in front of the models](0010-one-gateway-in-front-of-the-models.md) | accepted, amended by 11 |
| 11 | [The gateway knows who is calling](0011-the-gateway-knows-who-is-calling.md) | accepted, amended by 12 |
| 12 | [A token budget per caller](0012-a-token-budget-per-caller.md) | accepted |
| 13 | [The model server's grammar is a control, and the evals measure the model without it](0013-the-decoder-is-a-control.md) | accepted |
| 14 | [One way out, for a model outside](0014-one-way-out-for-a-model-outside.md) | accepted |
| 15 | [The agent acts for a person, with that person's rights](0015-the-agent-acts-for-a-person.md) | accepted |
| 16 | [Rotating the operator's key with the model served](0016-rotating-the-operators-key.md) | accepted |
| 17 | [No model is mounted while Kyverno is away](0017-no-model-while-kyverno-is-away.md) | accepted |
| 18 | [The boundary on AWS: a VPC with no route out, and no name lookup out](0018-the-boundary-on-aws.md) | accepted |
| 19 | [A GPU beside the CPU: the same model, the same weights, measured side by side](0019-a-gpu-beside-the-cpu.md) | accepted |
| 20 | [A node lost while it serves: two of everything the boundary depends on](0020-a-node-lost-while-it-serves.md) | accepted |
| 21 | [The company's documents, searched inside the boundary, with each person's rights](0021-the-companys-documents-with-each-persons-rights.md) | accepted |
| 22 | [The boundary on GKE: no route out but to Google's own front doors, and no name lookup out](0022-the-boundary-on-gke.md) | accepted |
| 23 | [The boundary on AKS: a network isolated cluster, no name lookup out, and one delete](0023-the-boundary-on-aks.md) | accepted for phase 1 |
| 24 | [A one-minute records credential from Vault, in place of the records key](0024-a-one-minute-records-credential-from-vault.md) | accepted on kind; the cloud legs wait |
| 25 | [Each cloud run's results, signed by the repository that ran it, on a branch that does not expire](0025-each-cloud-runs-results-signed-and-kept.md) | accepted |
| 26 | [The agent starts behind a gate on kind, and the API server is what the gate waits on](0026-the-agent-starts-behind-a-gate-on-kind.md) | accepted on kind; on EKS the first instant measured on every AWS run since 2026-12-15, and the gate whole, shown 2026-12-20; GKE and AKS wait |
| 27 | [What may be asked through each VPC endpoint: this account's identities, and what the cluster needs](0027-what-may-be-asked-through-each-vpc-endpoint.md) | built and shown on AWS, 2026-12-15; on the weekly schedule since 2026-12-17 |
| 28 | [An incident agent inside the boundary, judged by rules written before it runs](0028-an-incident-agent-judged-by-rules-written-first.md) | accepted; run once on each set with one model, and not shown to be better than the plain script |
