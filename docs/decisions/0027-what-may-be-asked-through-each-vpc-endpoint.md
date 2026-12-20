# 27. What may be asked through each VPC endpoint: this account's identities, and what the cluster needs

- Status: built and held by static checks, 2026-12-15; shown on AWS the same day, with the policies and with AWS's default (below); on the weekly schedule since 2026-12-17
- Date: 2026-12-15

## Context

ADR 18 gave the VPC no route out and no name lookup out, and seven private doors to AWS: the S3 gateway endpoint and six interface endpoints (`ecr.api`, `ecr.dkr`, `sts`, `ec2`, `eks`, `eks-auth`). It said who may reach each door, the VPC's own range on 443, and nothing about what may be asked through it. None of the seven carried a policy, so each had AWS's default, and the Amazon VPC guide says what that is: "The default endpoint policy grants full access to the endpoint."

Full access is wider than the route table suggests:

- **The S3 gateway endpoint is a prefix list of all of S3 in the region.** ECR's layers are in one bucket. Every other bucket in the region, anybody's, is behind the same route.
- **An interface endpoint answers any identity.** It does not ask whose credential signed the request. The node's role is narrow, but a credential from an account that is not this one is not held by that role's policy at all.

Together these are a way out that needs no route. A workload that holds a credential from another account, carried in by something the agent read or made for it by whoever fooled it, can write to that account's bucket through the S3 gateway or push to its registry through ECR's endpoints. AWS names the same risk in its data perimeter guidance: credentials from outside brought into a network, and data sent with them to an account outside.

Nothing in this repository claimed otherwise, and nothing checked it. A review of the AWS leg on 2026-12-15 asked what air-gapped means while seven endpoints carry AWS's default policy, and `aws/network.tf` on main had no `policy` on either resource.

## Decision

Every endpoint carries a policy (`aws/endpoint-policies.tf`). Each interface endpoint answers this account's identities alone (`aws:PrincipalAccount`, which AWS puts in every request and sets to `anonymous` for one nobody signed). Where the callers are few enough to name what they ask, the policy names it:

| Endpoint | What may be asked through it | Why this and no more |
|---|---|---|
| `s3` (gateway) | `s3:GetObject` on `prod-<region>-starport-layer-bucket`, ECR's layer bucket | AWS's own minimum for ECR. No identity is named: a layer is fetched with a URL that ECR signed with its own |
| `ecr.api`, `ecr.dkr` | a registry credential; pulls from this run's repositories (the kubelet's two actions and Kyverno's five) and from EKS's own registry in the region (the kubelet's two) | one policy on both, as AWS recommends. No push to any repository: the bundle is loaded from the connected side, outside the VPC |
| `sts` | `sts:GetCallerIdentity` | nothing here asks STS for a role: Kyverno and the EBS CSI driver get theirs from EKS Auth. EKS's guide lists this endpoint for IAM roles for service accounts, which this build does not use |
| `ec2` | every EC2 action | the callers are the node, the network plugin and the volume driver, each under an AWS managed policy that AWS edits (`AmazonEKS_CNI_Policy` is at its sixth version). A copy of their actions here would be wrong the day one changed |
| `eks` | `eks:DescribeCluster` on this run's cluster | the one EKS action the node's role holds |
| `eks-auth` | `eks-auth:AssumeRoleForPodIdentity` on this run's cluster | the one action EKS Auth has |

- **An endpoint policy grants nothing.** It is the most that may pass, and each role's own policy still decides. What the policies name is what the in-cluster roles already hold, so nothing that worked before them should stop, and on the first run with them nothing did (below).
- **A service that takes no endpoint policy is refused at plan.** AWS gives full access through an endpoint of such a service whatever policy is written. Terraform asks AWS for each service (`VpcEndpointPolicySupported`), and an endpoint for one that answers no is not planned.
- **An endpoint with no policy written for it is not planned either.** The interface endpoints take theirs from a map by name; a seventh name with no entry fails the lookup.
- **EKS's own registry is named by its account.** AWS publishes one account for each region whose ECR holds the add-ons' images; `eks_addon_registry_account` is us-east-1's, and it may be twelve digits and never a wildcard.

**The check, on every AWS run** (`tests/e2e/aws.sh`, step 4). Two requests for something the policies do not name, each made so that only the endpoint's policy can refuse it:

- **S3.** A pod and the node ask, over plain HTTP, for an object anybody on the internet may read, in a bucket that is not ECR's: Amazon Linux 2023's package mirror list, which a node's own `dnf` would ask for. S3 itself has no reason to refuse a public object, so 403 is the gateway endpoint's policy and 200 is an endpoint that gives every bucket. The control: the runner, outside the VPC, asks for the same object in the same minute and must get 200.
- **ECR.** The run makes one more repository in this account, outside the run's path (`<cluster>-outside/…`), and the connected side copies busybox into it by the digest the probes run. The node is then asked to pull from it. The node's role may pull from any repository (AWS's pull-only policy names `*`), so ECR itself has no reason to refuse, and a pull that fails with 403 is the endpoints' policy. The control: the operator's side reads the image in that repository first.
- **What the policy names still comes through.** Every pod in kube-system runs, and every image there is from EKS's own registry, pulled through the same endpoints since the node started.
- **STS, measured and not judged.** A pod has no AWS identity, and the one STS call that needs none is the federated one. A pod asks STS, through its endpoint, for a role in an account that is not this one, with a token that is no token, and the status is written down. Both runs below wrote HTTP 400, with the policy and with AWS's default. That is the status STS gives the same request from the internet, where its error names the token (`InvalidIdentityToken`, asked on 2026-12-15). The answer does not change with the policy, so this call does not show it, and no gate is set on it.

What counts as a refusal is one file, `tests/e2e/aws-endpoints.sh`. 403 from S3 is one. A pull the kubelet says was refused, read by its words, is one. No answer, a timeout, an object or an image that is not there, and a credential that failed are each a failure of the check: a dead path must not pass for a closed one.

**Shown their violation.** `endpoint_policies = false` (a choice on the dispatch, `true` for the schedule and for every dispatch that does not say otherwise) leaves all seven endpoints on AWS's default. On that run the pod and the node must read the object and the node must pull the image, and the S3 and ECR checks must fail. Run 49624175951 was that run (below).

**Static checks.**

- `aws`: the Terraform tests hold each policy to the table above, against a mocked provider, with 12 plants: either `policy` line removed, every bucket, every S3 action, a push, every repository of the account, every account's repositories, EC2 with no account, every STS action, any cluster for EKS Auth, a service that takes no policy planned anyway, and a registry account that is a wildcard.
- `endpoints`: the rule on answers made up for it, 28 cases, and the run held to asking it from the pod and from the node beside their controls, with 13 plants.

## Proof, on AWS

The workflow runs on main only (ADR 18), so the runs followed the merge. Both were by hand on 2026-12-15, from main at bf297b1, and each run's checks are kept signed on the `cloud-results` branch (ADR 25).

**With the policies, the agent's run:** [run 49610265367](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/49610265367), 103 of 103 checks.

- **The two refusals.** S3 answered 403 to the pod and to the node for the object in the bucket that is not ECR's, while the runner outside the VPC got 200 for it. The node's pull from the repository outside the run's path was refused with 403, while the operator's side read the same digest in that repository.
- **What the policies name came through.** The cluster came up. kube-system's 8 pods ran, every image from EKS's own registry. A pod started from the run's ECR by digest. Kyverno, whose role comes from EKS Auth, read ECR for all 15 admission checks, and the volume driver, whose role comes the same way, made Vault's volume through EC2's endpoint. The evals, the Vault drills and the game day passed as they did before the policies.
- **STS:** HTTP 400.
- **Cost:** 0.99 h on the run's clock, about $0.42 at the cost table's list prices. Nothing was left after the destroy.

**With AWS's default (`endpoint_policies = false`), the boundary alone:** [run 49624175951](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/49624175951), 22 checks, 19 passed and 3 failed.

- **The three that failed are the three this record added.** S3 answered 200 and gave the object to the pod and to the node, and the node pulled the image from the repository outside the run's path and the pod ran. The run stopped red at that step, as it must.
- **Every other check passed,** the controls of the three among them: the runner's 200 for the same object, and the same digest in the repository outside the path.
- **STS:** HTTP 400, as with the policy.
- **Cost:** 0.35 h, about $0.11 by the same prices. Nothing was left after the destroy.

**On the weekly schedule since 2026-12-17.** The first scheduled run with the policies, [run 50014648837](https://github.com/heyvaldemar/kubernetes-air-gapped-ai-agent/actions/runs/50014648837), from main at 9c79736: 138 of 138 checks. S3 answered a pod and the node with 403 for the object that the runner outside the VPC read with 200, and the node's pull from the repository outside the run's path was refused with 403. STS answered the call with no identity with HTTP 400, as in both runs by hand.

## What this does not claim

- **The four policies that name an identity and little else (STS, EC2, EKS, EKS Auth) are not shown refusing on a run.** To show an endpoint refusing another account's credential, a run would need one, and this repository creates none. They are held by the Terraform tests. STS's answer to a caller with no identity is measured, and it was HTTP 400 with the policy and without, so it says nothing about the policy.
- **One run each way.** The refusals were seen on one run and the answers without the policies on one run. The weekly run repeats the first; the second is repeated only by hand.
- **The ECR plant is a repository of this same account, not another account's.** The policy names what may be pulled by ARN, and a repository in another account is outside those names as the plant is, but no run has a second account to show it with.
- **A credential of this account still passes.** The node's role, read from the node's metadata by anything on the host network, may ask what that role may: pull this run's images and EKS's, describe EC2. The endpoint policy is not least privilege for the roles; their own policies are.
- **The S3 object is AWS's, and AWS may close it.** If the runner's control stops getting 200, the check fails and says why, and another public object is chosen.
- **The names still resolve.** The resolver answers every AWS service name in the region (ADR 18). A name is not a door: a service with no endpoint here has no route.
- **The operator's public endpoint** is as ADR 18 left it.

## Consequences

- No cost: an endpoint policy is free. One more ECR repository a run, holding one small image for the run's length, destroyed with the run and seen by its residue check.
- An add-on whose image is in another account's registry, or a run in another region, needs its registry named, and the kube-system control names the image that is not from EKS's registry.
- A site on IAM roles for service accounts adds a statement for `sts:AssumeRoleWithWebIdentity` on its own account's roles (`aws:ResourceAccount`): a federated caller has no principal account for the first statement to match.
- AWS's EC2 guide warns that with a policy that is not the default, some failed requests through the EC2 endpoint, those refused for their rate among them, may not reach CloudTrail.
- AWS says a changed endpoint policy can take a few minutes to take effect. These are set when the endpoints are made, before the cluster and its nodes exist, and no step changes them during a run.
- ECR's global token, which AWS's pull-only policy has allowed since 17 November 2026, is asked of AWS Sign-In, a service this VPC has no endpoint for. The regional token, `ecr:GetAuthorizationToken`, is the one the endpoint policy allows and the one a node in this VPC can ask for.

## Alternatives

- **Leave the default and rely on each role's policy.** A role's policy holds that role. It says nothing to a credential that is not the role's.
- **`aws:PrincipalOrgID` and `aws:ResourceOrgID`, as AWS's data perimeter examples write them.** The right keys for an organization. The validation account is one account, and `aws:PrincipalAccount` is the same control for one.
- **`aws:ResourceAccount` on the EC2 endpoint too.** AWS lists EC2 actions that do not carry the key, and what the cluster's roles may touch in EC2 is already named by their own policies. Left for a run whose CloudTrail record of what the cluster asked through the endpoint is read first.
- **A list of EC2 actions.** Three AWS managed policies, copied, and stale when AWS edits one.
- **A service control policy or a resource control policy.** They hold an account or an organization, and the validation account's guardrails belong to another repository. An endpoint policy is made with the VPC and goes where the VPC goes.
- **No STS endpoint.** Nothing here is known to need it. It stays, under the narrowest policy, until a run shows that nothing asks it; removing a door is a change to ADR 18.
- **A bucket policy that names the endpoint (`aws:sourceVpce`).** It decides who reaches this account's buckets. The question here is what leaves through the endpoint, to buckets that are not this account's.

## Sources

AWS's documentation, read on 2026-12-15:

- [Control access to VPC endpoints using endpoint policies](https://docs.aws.amazon.com/vpc/latest/privatelink/vpc-endpoints-access.html) and [Gateway endpoints for Amazon S3](https://docs.aws.amazon.com/vpc/latest/privatelink/vpc-endpoints-s3.html), Amazon VPC: the default policy, the principal of a gateway endpoint, how to ask whether a service takes a policy.
- [Amazon ECR interface VPC endpoints](https://docs.aws.amazon.com/AmazonECR/latest/userguide/vpc-endpoints.html): the layer bucket, the minimum S3 permission, one policy on both endpoints. [Private registry authentication](https://docs.aws.amazon.com/AmazonECR/latest/userguide/registry_auth.html): the regional and the global token.
- [Deploy private clusters with limited internet access](https://docs.aws.amazon.com/eks/latest/userguide/private-clusters.html) and [View Amazon container image registries for Amazon EKS add-ons](https://docs.aws.amazon.com/eks/latest/userguide/add-ons-images.html), Amazon EKS: which endpoint is for what, and the registry account for each region.
- [Control access to AWS STS with VPC endpoint policies](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_sts_vpc_endpoint_policies.html) and the [global condition keys](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_condition-keys.html), IAM: which keys a federated caller has, and which actions do not carry `aws:ResourceAccount`.
- [Access Amazon EC2 using an interface VPC endpoint](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/interface-vpc-endpoints.html): the note on CloudTrail.
- The managed policies `AmazonEC2ContainerRegistryPullOnly`, `AmazonEKSWorkerNodePolicy` and `AmazonEKS_CNI_Policy`, in the AWS managed policy reference, and the service reference for `ecr`, `eks`, `eks-auth` and `sts`: what each caller's role holds, and what each action's resource is.
- AWS's [data perimeter policy examples](https://github.com/aws-samples/data-perimeter-policy-examples): the endpoint policies for S3, ECR, EC2 and STS, and the list of service-owned resources.

## How to explain this to a customer

Your cluster has no road to the internet, and a few private doors to the AWS services it needs. Until now each door asked only where a visitor came from. A door that does not ask who you are will serve anybody standing inside: a program in your network that was handed a key to somebody else's AWS account could carry your data through the storage door into their bucket, and no firewall would see a road. Now each door serves your account alone, and the storage door opens onto the one shelf the cluster reads its software from. The weekly test stands inside and asks two of those doors for something that is not yours to give. They must say no, and one run with the rule off must show them saying yes; this record names both runs.
