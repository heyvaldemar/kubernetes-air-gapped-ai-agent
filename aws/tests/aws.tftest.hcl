# What the boundary on AWS promises (ADR 18), checked on a plan against a
# mocked AWS provider: no account, no credentials, no cost. Run by static
# check "aws"; what no plan can show (an internet gateway, a NAT gateway or a
# route declared anywhere: a route table's routes are only known after apply)
# the same check reads from the files, and tests/e2e/aws.sh tries on AWS.

mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012", arn = "arn:aws:sts::123456789012:assumed-role/platform-validation-create/run" }
  }
  mock_data "aws_partition" {
    defaults = { partition = "aws" }
  }
  mock_data "aws_iam_session_context" {
    defaults = { issuer_arn = "arn:aws:iam::123456789012:role/platform-validation-create" }
  }
  mock_data "aws_availability_zones" {
    defaults = { names = ["us-east-1a", "us-east-1b", "us-east-1c", "us-east-1d", "us-east-1e", "us-east-1f"] }
  }
  # Where EC2 offers the GPU node's types: not in us-east-1e.
  mock_data "aws_ec2_instance_type_offerings" {
    defaults = { locations = ["us-east-1a", "us-east-1b", "us-east-1c", "us-east-1d", "us-east-1f"] }
  }
  # For the one run that applies: the provider checks that a role's ARN and
  # a launch template's id are what they say before a cluster or a node
  # group takes them.
  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::123456789012:role/reference-platform-mocked" }
  }
  mock_resource "aws_launch_template" {
    defaults = { id = "lt-0123456789abcdef0", latest_version = 1 }
  }
  # AWS's answer for each service an endpoint is made for: it takes an
  # endpoint policy (ADR 27).
  mock_data "aws_vpc_endpoint_service" {
    defaults = { vpc_endpoint_policy_supported = true }
  }
}

variables {
  run_id                   = "12345678901"
  cluster_name             = "reference-platform-airgap-12345678901"
  operator_cidrs           = ["203.0.113.7/32"]
  iam_permissions_boundary = "arn:aws:iam::123456789012:policy/platform-validation-boundary"
}

run "no_route_out" {
  command = plan

  assert {
    condition     = alltrue([for s in aws_subnet.private : s.map_public_ip_on_launch == false])
    error_message = "no subnet gives anything a public address"
  }
  assert {
    condition     = aws_vpc_endpoint.s3.vpc_endpoint_type == "Gateway" && length(aws_subnet.private) == 2
    error_message = "two private subnets, and S3 through a gateway endpoint"
  }
}

run "aws_reached_privately" {
  command = plan

  assert {
    condition     = toset(keys(aws_vpc_endpoint.interface)) == toset(["ecr.api", "ecr.dkr", "sts", "ec2", "eks", "eks-auth"])
    error_message = "ECR, STS, EC2, EKS and EKS Auth each through an interface endpoint"
  }
  assert {
    condition     = alltrue([for e in aws_vpc_endpoint.interface : e.private_dns_enabled])
    error_message = "the endpoints answer the services' own names, so nothing needs a public address for them"
  }
  assert {
    condition     = aws_vpc_security_group_ingress_rule.endpoints_https.cidr_ipv4 == "10.42.0.0/16" && aws_vpc_security_group_ingress_rule.endpoints_https.from_port == 443 && aws_vpc_security_group_ingress_rule.endpoints_https.to_port == 443
    error_message = "the endpoints answer HTTPS from the VPC and nothing else"
  }
}

# ADR 27: what may be asked through each endpoint. An endpoint with no policy
# has AWS's default, full access, for any account's identity.
run "the_s3_gateway_gives_ecrs_layers_and_nothing_else" {
  command = plan

  assert {
    condition     = length(jsondecode(aws_vpc_endpoint.s3.policy).Statement) == 1
    error_message = "the S3 gateway endpoint's policy is one statement"
  }
  assert {
    condition     = alltrue([for s in jsondecode(aws_vpc_endpoint.s3.policy).Statement : s.Effect == "Allow" && join(" ", flatten([s.Action])) == "s3:GetObject" && join(" ", flatten([s.Resource])) == "arn:aws:s3:::prod-us-east-1-starport-layer-bucket/*"])
    error_message = "through the S3 gateway endpoint: GetObject on ECR's layer bucket in the region, no other action and no other bucket"
  }
}

run "the_ecr_endpoints_give_pulls_from_this_run_and_from_eks" {
  command = plan

  assert {
    condition     = aws_vpc_endpoint.interface["ecr.api"].policy == aws_vpc_endpoint.interface["ecr.dkr"].policy
    error_message = "ECR's two endpoints carry one policy, as AWS recommends"
  }
  assert {
    condition = alltrue(flatten([
      for s in jsondecode(aws_vpc_endpoint.interface["ecr.dkr"].policy).Statement : [
        for a in flatten([s.Action]) : contains(["ecr:GetAuthorizationToken", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability", "ecr:DescribeImages", "ecr:ListImages"], a)
      ]
    ]))
    error_message = "through ECR's endpoints images are read; nothing is pushed, deleted or changed"
  }
  assert {
    condition = alltrue([
      for s in jsondecode(aws_vpc_endpoint.interface["ecr.dkr"].policy).Statement :
      join(" ", flatten([s.Action])) == "ecr:GetAuthorizationToken" || contains(["arn:aws:ecr:us-east-1:123456789012:repository/reference-platform-airgap-12345678901/*", "arn:aws:ecr:us-east-1:602401143452:repository/*"], join(" ", flatten([s.Resource])))
    ])
    error_message = "pulls are from this run's repositories and from EKS's own registry in the region, no other repository of this account or of any other"
  }
  assert {
    condition = alltrue([
      for s in jsondecode(aws_vpc_endpoint.interface["ecr.dkr"].policy).Statement :
      join(" ", flatten([s.Resource])) != "arn:aws:ecr:us-east-1:602401143452:repository/*" || length(setsubtract(flatten([s.Action]), ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"])) == 0
    ])
    error_message = "from EKS's registry the node pulls, with the two actions its role holds, and nothing more"
  }
  assert {
    condition     = !startswith(aws_ecr_repository.outside.name, "${var.cluster_name}/") && startswith(aws_ecr_repository.outside.name, "reference-platform-airgap-12345678901-outside/")
    error_message = "the endpoint check's plant is a repository of this account that the policy's path does not cover"
  }
}

run "every_interface_endpoint_answers_this_account_alone" {
  command = plan

  assert {
    condition = alltrue(flatten([
      for e in aws_vpc_endpoint.interface : [
        for s in jsondecode(e.policy).Statement : s.Effect == "Allow" && try(s.Condition.StringEquals["aws:PrincipalAccount"], "") == "123456789012"
      ]
    ]))
    error_message = "every statement on every interface endpoint allows, and allows this account's identities alone"
  }
  assert {
    condition = alltrue(flatten([
      for name, e in aws_vpc_endpoint.interface : [
        for s in jsondecode(e.policy).Statement : [for a in flatten([s.Action]) : startswith(a, "${split(".", name)[0]}:")]
      ]
    ]))
    error_message = "no endpoint's policy names an action of another service, or every action of every service"
  }
  assert {
    condition     = join(" ", flatten([for s in jsondecode(aws_vpc_endpoint.interface["sts"].policy).Statement : s.Action])) == "sts:GetCallerIdentity"
    error_message = "through STS's endpoint a caller learns who it is; no role is asked for"
  }
  assert {
    condition     = join(" ", flatten([for s in jsondecode(aws_vpc_endpoint.interface["eks"].policy).Statement : [s.Action, s.Resource]])) == "eks:DescribeCluster arn:aws:eks:us-east-1:123456789012:cluster/reference-platform-airgap-12345678901"
    error_message = "through EKS's endpoint: DescribeCluster on this run's cluster"
  }
  assert {
    condition     = join(" ", flatten([for s in jsondecode(aws_vpc_endpoint.interface["eks-auth"].policy).Statement : [s.Action, s.Resource]])) == "eks-auth:AssumeRoleForPodIdentity arn:aws:eks:us-east-1:123456789012:cluster/reference-platform-airgap-12345678901"
    error_message = "through EKS Auth's endpoint: a Pod Identity credential in this run's cluster"
  }
  assert {
    condition     = join(" ", flatten([for s in jsondecode(aws_vpc_endpoint.interface["ec2"].policy).Statement : s.Action])) == "ec2:*"
    error_message = "through EC2's endpoint: EC2's actions, which each caller's own role narrows"
  }
}

# The one run that shows the endpoint checks their violation.
run "endpoint_policies_off_is_the_violation" {
  command = plan

  variables {
    endpoint_policies = false
  }

  assert {
    condition     = output.endpoint_policies == false
    error_message = "with endpoint_policies off the endpoints are left AWS's default policy, and the run says so"
  }
}

# A service that takes no endpoint policy would give full access in silence.
run "a_service_that_takes_no_endpoint_policy_is_refused" {
  command = plan

  override_data {
    target = data.aws_vpc_endpoint_service.interface["sts"]
    values = { vpc_endpoint_policy_supported = false }
  }

  expect_failures = [aws_vpc_endpoint.interface]
}

run "an_s3_gateway_that_takes_no_endpoint_policy_is_refused" {
  command = plan

  override_data {
    target = data.aws_vpc_endpoint_service.s3
    values = { vpc_endpoint_policy_supported = false }
  }

  expect_failures = [aws_vpc_endpoint.s3]
}

run "an_add_on_registry_that_is_every_account_is_refused" {
  command = plan

  variables {
    eks_addon_registry_account = "*"
  }

  expect_failures = [var.eks_addon_registry_account]
}

run "no_name_lookup_out" {
  command = plan

  assert {
    condition     = aws_route53_resolver_firewall_rule.block_everything_else.action == "BLOCK" && aws_route53_resolver_firewall_rule.block_everything_else.block_response == "NXDOMAIN"
    error_message = "every name outside the allow list is refused, NXDOMAIN"
  }
  assert {
    condition     = toset(aws_route53_resolver_firewall_domain_list.everything.domains) == toset(["*"])
    error_message = "the refusal covers every name"
  }
  assert {
    condition     = aws_route53_resolver_firewall_rule.allow_aws.priority < aws_route53_resolver_firewall_rule.block_everything_else.priority
    error_message = "the AWS names are allowed before everything else is refused"
  }
  assert {
    condition     = alltrue([for d in aws_route53_resolver_firewall_domain_list.aws.domains : endswith(d, "amazonaws.com") || endswith(d, ".internal") || d == "eks-auth.us-east-1.api.aws"])
    error_message = "the allow list holds AWS's names, the VPC's internal ones and EKS Auth's by its full name, nothing on the open internet"
  }
  assert {
    condition     = length(aws_route53_resolver_firewall_rule_group_association.this) == 1
    error_message = "the rule group is on the VPC by default"
  }
  assert {
    condition     = aws_route53_resolver_firewall_config.this.firewall_fail_open == "DISABLED"
    error_message = "a firewall that cannot decide refuses: fail-open is off"
  }
}

# The one run that shows the DNS check its violation.
run "dns_firewall_off_is_the_violation" {
  command = plan

  variables {
    dns_firewall = false
  }

  assert {
    condition     = length(aws_route53_resolver_firewall_rule_group_association.this) == 0
    error_message = "with dns_firewall off, the rule group is not on the VPC"
  }
}

run "the_api_from_the_operator_only" {
  command = plan

  assert {
    condition     = aws_eks_cluster.this.vpc_config[0].public_access_cidrs == toset(["203.0.113.7/32"]) && aws_eks_cluster.this.vpc_config[0].endpoint_private_access
    error_message = "the API's public endpoint answers the operator's one address; the nodes use the private one"
  }
  assert {
    condition     = aws_eks_cluster.this.access_config[0].authentication_mode == "API" && aws_eks_cluster.this.access_config[0].bootstrap_cluster_creator_admin_permissions == false
    error_message = "access entries only, and no administrator by default"
  }
}

run "an_open_api_is_refused" {
  command = plan

  variables {
    operator_cidrs = ["0.0.0.0/0"]
  }

  expect_failures = [var.operator_cidrs]
}

run "every_role_carries_the_boundary" {
  command = plan

  assert {
    condition     = alltrue([for r in [aws_iam_role.cluster, aws_iam_role.node, aws_iam_role.kyverno, aws_iam_role.ebs_csi] : r.permissions_boundary == var.iam_permissions_boundary])
    error_message = "every role a run makes carries the account's permissions boundary"
  }
  assert {
    condition     = alltrue([for r in [aws_iam_role.cluster, aws_iam_role.node, aws_iam_role.kyverno, aws_iam_role.ebs_csi] : startswith(r.name, "reference-platform")])
    error_message = "every role is under the prefix the account's guardrails allow"
  }
}

run "a_name_outside_the_guardrails_is_refused" {
  command = plan

  variables {
    cluster_name = "airgap-12345678901"
  }

  expect_failures = [var.cluster_name]
}

run "the_node" {
  command = plan

  assert {
    condition     = aws_launch_template.node.metadata_options[0].http_tokens == "required" && aws_launch_template.node.metadata_options[0].http_put_response_hop_limit == 1
    error_message = "IMDSv2 only, one hop: a pod cannot read the node's credentials"
  }
  assert {
    condition     = aws_eks_node_group.this.scaling_config[0].max_size == 1
    error_message = "one node"
  }
}

# Phase 2: what the agent needs on top of the boundary.
run "kyverno_reads_this_runs_images_as_itself" {
  command = plan

  assert {
    condition     = jsondecode(aws_iam_role.kyverno.assume_role_policy).Statement[0].Principal.Service == "pods.eks.amazonaws.com"
    error_message = "Kyverno's role is assumed through EKS Pod Identity, by no one else"
  }
  assert {
    condition     = aws_eks_pod_identity_association.kyverno.namespace == "kyverno" && aws_eks_pod_identity_association.kyverno.service_account == "kyverno-admission-controller"
    error_message = "the role goes to the admission controller's service account and no other"
  }
  assert {
    condition = alltrue([
      for s in jsondecode(aws_iam_role_policy.kyverno.policy).Statement :
      s.Action == "ecr:GetAuthorizationToken" || s.Resource == "arn:aws:ecr:us-east-1:123456789012:repository/reference-platform-airgap-12345678901/*"
    ])
    error_message = "Kyverno reads this run's repositories and nothing else"
  }
  assert {
    condition = alltrue(flatten([
      for s in jsondecode(aws_iam_role_policy.kyverno.policy).Statement : [
        for a in flatten([s.Action]) : contains(["ecr:GetAuthorizationToken", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability", "ecr:DescribeImages", "ecr:ListImages"], a)
      ]
    ]))
    error_message = "Kyverno's role reads images; it can write, delete or change nothing"
  }
}

# Vault's volume (ADR 24): the EBS CSI driver, as itself, and every volume
# it makes tagged with the run, since no Terraform state holds one.
run "vaults_volume_driver" {
  command = plan

  assert {
    condition     = jsondecode(aws_iam_role.ebs_csi.assume_role_policy).Statement[0].Principal.Service == "pods.eks.amazonaws.com" && aws_iam_role_policy_attachment.ebs_csi.policy_arn == "arn:aws:iam::aws:policy/service-role/AmazonEBSCSIDriverPolicy"
    error_message = "the EBS CSI driver's role is assumed through EKS Pod Identity and holds AWS's policy for the driver, nothing more"
  }
  assert {
    condition     = aws_eks_pod_identity_association.ebs_csi.namespace == "kube-system" && aws_eks_pod_identity_association.ebs_csi.service_account == "ebs-csi-controller-sa"
    error_message = "the role goes to the driver's controller alone"
  }
  assert {
    condition     = jsondecode(aws_eks_addon.after_nodes["aws-ebs-csi-driver"].configuration_values).controller.extraVolumeTags["airgap.heyvaldemar.com/cluster"] == var.cluster_name && jsondecode(aws_eks_addon.after_nodes["aws-ebs-csi-driver"].configuration_values).controller.extraVolumeTags["airgap.heyvaldemar.com/project"] == "kubernetes-air-gapped-ai-agent"
    error_message = "every volume the driver makes carries the run's cluster and the project, for residue and the sweep to find"
  }
}

run "network_policies_are_enforced" {
  command = plan

  assert {
    condition     = jsondecode(aws_eks_addon.before_nodes["vpc-cni"].configuration_values).enableNetworkPolicy == "true"
    error_message = "the VPC CNI enforces NetworkPolicies; without it the agent's would be accepted and enforce nothing"
  }
  assert {
    condition     = contains(keys(aws_eks_addon.before_nodes), "eks-pod-identity-agent")
    error_message = "the Pod Identity agent is on, before the node"
  }
  assert {
    condition     = jsondecode(aws_eks_addon.before_nodes["vpc-cni"].configuration_values).env.NETWORK_POLICY_ENFORCING_MODE == "standard"
    error_message = "the cluster is made in standard mode, written out: nothing here gives kube-system the policies strict asks of it"
  }
}

# ADR 26, "On EKS": the second apply that turns the plugin to strict.
run "strict_mode_when_the_run_turns_it" {
  command = plan

  variables {
    network_policy_mode = "strict"
  }

  assert {
    condition     = jsondecode(aws_eks_addon.before_nodes["vpc-cni"].configuration_values).env.NETWORK_POLICY_ENFORCING_MODE == "strict" && jsondecode(aws_eks_addon.before_nodes["vpc-cni"].configuration_values).enableNetworkPolicy == "true"
    error_message = "with network_policy_mode strict the VPC CNI starts a new pod with everything denied, and still enforces"
  }
}

run "a_mode_the_plugin_does_not_have_is_refused" {
  command = plan

  variables {
    network_policy_mode = "off"
  }

  expect_failures = [var.network_policy_mode]
}

run "the_registry_inside" {
  command = plan

  variables {
    images = ["docker.io/library/busybox", "models/granite-4.0-1b", "ghcr.io/ggml-org/llama.cpp"]
  }

  assert {
    condition     = toset([for r in aws_ecr_repository.this : r.name]) == toset(["reference-platform-airgap-12345678901/docker.io/library/busybox", "reference-platform-airgap-12345678901/models/granite-4.0-1b", "reference-platform-airgap-12345678901/ghcr.io/ggml-org/llama.cpp"])
    error_message = "one repository per image the bundle carries, under the cluster's name by the image's original path"
  }
  assert {
    condition     = alltrue([for r in aws_ecr_repository.this : r.image_tag_mutability == "IMMUTABLE"])
    error_message = "a tag in the registry inside, once loaded, names the same bytes for the rest of the run"
  }
}

run "an_image_ecr_cannot_name_is_refused" {
  command = plan

  variables {
    images = ["Docker.io/library/busybox"]
  }

  expect_failures = [var.images]
}

# ADR 19: a GPU node only when asked, and only for what asks for a GPU.
run "no_gpu_unless_asked" {
  command = plan

  assert {
    condition     = length(aws_eks_node_group.gpu) == 0 && length(aws_launch_template.gpu) == 0
    error_message = "a run without gpu makes no GPU node"
  }
  assert {
    condition     = length(aws_subnet.gpu) == 0 && length(output.gpu_zones) == 0
    error_message = "a run without gpu makes no GPU subnet"
  }
}

run "the_gpu_node" {
  command = plan

  variables {
    gpu = true
  }

  assert {
    condition     = aws_eks_node_group.gpu[0].ami_type == "AL2023_x86_64_NVIDIA" && aws_eks_node_group.gpu[0].instance_types == tolist(["g6.xlarge", "g5.xlarge"]) && aws_eks_node_group.gpu[0].scaling_config[0].max_size == 1
    error_message = "one g6.xlarge on EKS's NVIDIA image, or a g5.xlarge when EC2 has no g6.xlarge"
  }
  assert {
    condition     = anytrue([for t in aws_eks_node_group.gpu[0].taint : t.key == "nvidia.com/gpu" && t.effect == "NO_SCHEDULE"])
    error_message = "the GPU node is tainted: only what asks for a GPU lands on it"
  }
  assert {
    condition     = aws_launch_template.gpu[0].metadata_options[0].http_tokens == "required" && aws_launch_template.gpu[0].metadata_options[0].http_put_response_hop_limit == 1
    error_message = "IMDSv2 only, one hop, on the GPU node too"
  }
}

# 2026-11-11: the GPU node in whichever zone has a GPU, and the GPU subnets
# as closed as the two the boundary is checked in.
run "the_gpu_node_in_every_zone_that_offers_it" {
  command = plan

  variables {
    gpu = true
  }

  assert {
    condition     = join(" ", [for s in aws_subnet.gpu : s.availability_zone]) == "us-east-1c us-east-1d us-east-1f"
    error_message = "a GPU subnet in every other zone that offers each of the node's types, and none where they are not offered (us-east-1e)"
  }
  assert {
    condition     = join(" ", output.gpu_zones) == "us-east-1a us-east-1b us-east-1c us-east-1d us-east-1f"
    error_message = "the GPU node group asks in the run's two zones and in every other that offers its types"
  }
  assert {
    condition     = alltrue([for s in aws_subnet.gpu : s.map_public_ip_on_launch == false]) && length(aws_route_table_association.gpu) == length(aws_subnet.gpu)
    error_message = "no GPU subnet gives anything a public address, and each is on a route table"
  }
  assert {
    condition     = length(setintersection([for s in aws_subnet.gpu : s.cidr_block], [for s in aws_subnet.private : s.cidr_block])) == 0 && alltrue([for s in aws_subnet.gpu : cidrhost(s.cidr_block, 0) != cidrhost("10.42.0.0/16", 0) && startswith(s.cidr_block, "10.42.")])
    error_message = "the GPU subnets are inside the VPC's range, which the endpoints answer, and overlap neither private subnet"
  }
}

# A zone that offers one of the node's types and not the other gets no
# GPU subnet: the node group asks for both types in every subnet it has.
run "a_gpu_zone_offers_every_type_the_node_may_be" {
  command = plan

  variables {
    gpu = true
  }

  override_data {
    target = data.aws_ec2_instance_type_offerings.gpu["g5.xlarge"]
    values = { locations = ["us-east-1a", "us-east-1b", "us-east-1c", "us-east-1e", "us-east-1f"] }
  }

  assert {
    condition     = join(" ", [for s in aws_subnet.gpu : s.availability_zone]) == "us-east-1c us-east-1f"
    error_message = "with the A10G offered in a, b, c, e and f and the L4 in a, b, c, d and f, the GPU subnets are in c and f: not in d or e, which offer one type alone"
  }
}

# The node group itself spans them: only an apply knows a subnet's id.
run "the_gpu_node_group_spans_every_gpu_zone" {
  command = apply

  variables {
    gpu = true
  }

  assert {
    condition     = length(aws_eks_node_group.gpu[0].subnet_ids) == 5 && length(setsubtract(toset(aws_subnet.gpu[*].id), aws_eks_node_group.gpu[0].subnet_ids)) == 0
    error_message = "the GPU node group asks in all five subnets, the two private ones and the three GPU ones"
  }
  assert {
    condition     = toset(aws_route_table_association.gpu[*].route_table_id) == toset([aws_route_table.private[0].id])
    error_message = "the GPU subnets are on the first private subnet's route table: the VPC's own range and S3's prefix list, nothing else"
  }
  assert {
    condition     = toset(aws_vpc_endpoint.s3.route_table_ids) == toset(aws_route_table.private[*].id)
    error_message = "S3's gateway endpoint is on the private route tables, the one the GPU subnets use among them"
  }
}

run "a_gpu_beyond_the_quota_is_refused" {
  command = plan

  variables {
    gpu                = true
    gpu_instance_types = ["g6.xlarge", "p5.48xlarge"]
  }

  expect_failures = [var.gpu_instance_types]
}

run "no_gpu_type_at_all_is_refused" {
  command = plan

  variables {
    gpu                = true
    gpu_instance_types = []
  }

  expect_failures = [var.gpu_instance_types]
}

# ADR 20: two CPU nodes only for the node-loss drill, and never more.
run "one_cpu_node_unless_asked" {
  command = plan

  assert {
    condition     = aws_eks_node_group.this.scaling_config[0].desired_size == 1 && aws_eks_node_group.this.scaling_config[0].max_size == 1
    error_message = "a run without the drill has one CPU node"
  }
}

run "two_cpu_nodes_for_the_drill" {
  command = plan

  variables {
    nodes = 2
  }

  assert {
    condition     = aws_eks_node_group.this.scaling_config[0].desired_size == 2 && aws_eks_node_group.this.scaling_config[0].min_size == 2 && aws_eks_node_group.this.scaling_config[0].max_size == 2
    error_message = "two CPU nodes, and the node group replaces the one it loses"
  }
}

run "more_nodes_are_refused" {
  command = plan

  variables {
    nodes = 3
  }

  expect_failures = [var.nodes]
}
