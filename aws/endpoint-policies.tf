# WHAT MAY BE ASKED THROUGH EACH ENDPOINT (ADR 27). An endpoint with no
# policy of its own carries AWS's default, full access: any identity, of any
# account, asking anything of anything the service holds. On a network with
# no route out that is still a way out. A workload that brought a credential
# from an account that is not this one could write to that account's bucket
# through the S3 gateway, or push to its registry through ECR's endpoints,
# and no route table would show it.
#
# Each endpoint here answers this account's identities alone, and names what
# they may ask wherever the callers are few enough to name it for:
#
#   s3        GetObject on ECR's layer bucket in the region, and nothing
#             else. No identity is named: a layer is fetched with a URL that
#             ECR signed with its own.
#   ecr.api   A registry credential, and pulls from this run's repositories
#   ecr.dkr   and from EKS's own registry, where the add-ons' images are. No
#             push, to any repository: the bundle is loaded from the
#             connected side, outside the VPC.
#   sts       GetCallerIdentity. Nothing here asks STS for a role: Kyverno
#             and the EBS CSI driver get theirs from EKS Auth. A site on IAM
#             roles for service accounts adds AssumeRoleWithWebIdentity for
#             its own account's roles.
#   ec2       Every action, for this account's identities. The callers are
#             the node, the network plugin and the volume driver, and what
#             each may do is in an AWS managed policy that AWS edits; a copy
#             of the three here would be wrong the day one of them changed.
#   eks       DescribeCluster on this run's cluster, the one EKS action the
#             node's role holds.
#   eks-auth  AssumeRoleForPodIdentity on this run's cluster.
#
# An endpoint policy grants nothing: it is the most that may pass, and each
# role's own policy still decides. What may be asked is what those roles
# already hold, so nothing that worked before the policies stops.

locals {
  account = data.aws_caller_identity.current.account_id
  # The key is in every request, "anonymous" for one nobody signed.
  this_account = { StringEquals = { "aws:PrincipalAccount" = local.account } }
  cluster_arn  = "arn:${local.partition}:eks:${var.region}:${local.account}:cluster/${var.cluster_name}"

  s3_endpoint_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "EcrLayersAndNothingElse"
      Effect    = "Allow"
      Principal = "*"
      Action    = "s3:GetObject"
      Resource  = "arn:${local.partition}:s3:::prod-${var.region}-starport-layer-bucket/*"
    }]
  })

  ecr_endpoint_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        # A registry credential is asked for account-wide; what it can
        # read is the next two statements.
        Sid       = "ARegistryCredential"
        Effect    = "Allow"
        Principal = "*"
        Action    = "ecr:GetAuthorizationToken"
        Resource  = "*"
        Condition = local.this_account
      },
      {
        # The kubelet's two actions and Kyverno's five (admission.tf).
        Sid       = "PullThisRunsImages"
        Effect    = "Allow"
        Principal = "*"
        Action    = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability", "ecr:DescribeImages", "ecr:ListImages"]
        Resource  = "arn:${local.partition}:ecr:${var.region}:${local.account}:repository/${var.cluster_name}/*"
        Condition = local.this_account
      },
      {
        Sid       = "PullEksAddOns"
        Effect    = "Allow"
        Principal = "*"
        Action    = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"]
        Resource  = "arn:${local.partition}:ecr:${var.region}:${var.eks_addon_registry_account}:repository/*"
        Condition = local.this_account
      },
    ]
  })

  interface_endpoint_policies = {
    "ecr.api" = local.ecr_endpoint_policy
    "ecr.dkr" = local.ecr_endpoint_policy
    "sts" = jsonencode({
      Version = "2012-10-17"
      Statement = [{
        Sid       = "WhoAmIAndNoRole"
        Effect    = "Allow"
        Principal = "*"
        Action    = "sts:GetCallerIdentity"
        Resource  = "*"
        Condition = local.this_account
      }]
    })
    "ec2" = jsonencode({
      Version = "2012-10-17"
      Statement = [{
        Sid       = "ThisAccountsIdentities"
        Effect    = "Allow"
        Principal = "*"
        Action    = "ec2:*"
        Resource  = "*"
        Condition = local.this_account
      }]
    })
    "eks" = jsonencode({
      Version = "2012-10-17"
      Statement = [{
        Sid       = "DescribeThisCluster"
        Effect    = "Allow"
        Principal = "*"
        Action    = "eks:DescribeCluster"
        Resource  = local.cluster_arn
        Condition = local.this_account
      }]
    })
    "eks-auth" = jsonencode({
      Version = "2012-10-17"
      Statement = [{
        Sid       = "PodIdentityInThisCluster"
        Effect    = "Allow"
        Principal = "*"
        Action    = "eks-auth:AssumeRoleForPodIdentity"
        Resource  = local.cluster_arn
        Condition = local.this_account
      }]
    })
  }
}

# A service that takes no endpoint policy gives full access through its
# endpoint whatever is written above, and says nothing. AWS answers which do
# (VpcEndpointPolicySupported), and each endpoint below refuses to be planned
# for a service that does not.
data "aws_vpc_endpoint_service" "s3" {
  service      = "s3"
  service_type = "Gateway"
}

data "aws_vpc_endpoint_service" "interface" {
  for_each     = toset(local.interface_endpoints)
  service      = each.value
  service_type = "Interface"
}
