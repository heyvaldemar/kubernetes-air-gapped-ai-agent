# A VPC with no way out (ADR 18). No internet gateway and no NAT gateway are
# declared anywhere in this directory, and static check "aws" fails if one
# is. Each private subnet's route table holds the VPC's own range, which AWS
# adds itself, and the S3 gateway endpoint's prefix list. Nothing else.

data "aws_availability_zones" "available" {
  state = "available"
  filter {
    name   = "opt-in-status"
    values = ["opt-in-not-required"]
  }
}

locals {
  azs     = slice(data.aws_availability_zones.available.names, 0, 2)
  subnets = [for i, _ in local.azs : cidrsubnet(var.vpc_cidr, 4, i)]
  # What the nodes and pods reach in AWS, each through an interface endpoint
  # in the VPC: the image registry (its API and its Docker endpoint), STS,
  # EC2 for the node's own bootstrap, EKS, and EKS Auth, where the Pod
  # Identity agent gets Kyverno its role's credential.
  interface_endpoints = ["ecr.api", "ecr.dkr", "sts", "ec2", "eks", "eks-auth"]
}

resource "aws_vpc" "this" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = var.cluster_name }
}

# The default security group allows all traffic between its members. Nothing
# uses it; with no rules, nothing can by accident.
resource "aws_default_security_group" "this" {
  vpc_id = aws_vpc.this.id
  tags   = { Name = "${var.cluster_name}-default-unused" }
}

resource "aws_subnet" "private" {
  count                   = length(local.azs)
  vpc_id                  = aws_vpc.this.id
  cidr_block              = local.subnets[count.index]
  availability_zone       = local.azs[count.index]
  map_public_ip_on_launch = false
  tags                    = { Name = "${var.cluster_name}-private-${local.azs[count.index]}" }
}

resource "aws_route_table" "private" {
  count  = length(local.azs)
  vpc_id = aws_vpc.this.id
  tags   = { Name = "${var.cluster_name}-private-${local.azs[count.index]}" }
}

resource "aws_route_table_association" "private" {
  count          = length(local.azs)
  subnet_id      = aws_subnet.private[count.index].id
  route_table_id = aws_route_table.private[count.index].id
}

# The GPU node's other zones (ADR 19, 2026-11-11), made with the GPU node
# and gone with it: one more private subnet in every other zone of the
# region that offers each type the node may be, so the node group can take
# a GPU wherever EC2 has one. Runs 42005832115 and 42036957092 were refused
# g6.xlarge in us-east-1a and us-east-1b, the run's two zones, for half an
# hour each. A subnet costs nothing. These hold no endpoint: the six
# interface endpoints stay in the first two zones and answer the whole VPC,
# and the route table is the first private subnet's own, the VPC's range and
# the S3 prefix list, so a GPU subnet has no more of a way out than that one.
data "aws_ec2_instance_type_offerings" "gpu" {
  for_each      = var.gpu ? toset(var.gpu_instance_types) : toset([])
  location_type = "availability-zone"
  filter {
    name   = "instance-type"
    values = [each.value]
  }
}

locals {
  gpu_azs = var.gpu ? sort(tolist(setsubtract(
    setintersection(toset(data.aws_availability_zones.available.names), [for o in data.aws_ec2_instance_type_offerings.gpu : toset(o.locations)]...),
    toset(local.azs),
  ))) : []
}

resource "aws_subnet" "gpu" {
  count                   = length(local.gpu_azs)
  vpc_id                  = aws_vpc.this.id
  cidr_block              = cidrsubnet(var.vpc_cidr, 4, 8 + count.index)
  availability_zone       = local.gpu_azs[count.index]
  map_public_ip_on_launch = false
  tags                    = { Name = "${var.cluster_name}-gpu-${local.gpu_azs[count.index]}" }
}

resource "aws_route_table_association" "gpu" {
  count          = length(local.gpu_azs)
  subnet_id      = aws_subnet.gpu[count.index].id
  route_table_id = aws_route_table.private[0].id
}

# ECR keeps image layers in S3, so the nodes reach S3 too: through a gateway
# endpoint, a prefix list in the route tables, at no cost. The prefix list
# is all of S3 in the region; the endpoint's policy is what holds a request
# to ECR's one bucket (endpoint-policies.tf, ADR 27). With endpoint_policies
# off the endpoint has AWS's default, full access: the one run that shows
# the endpoint checks their violation.
resource "aws_vpc_endpoint" "s3" {
  vpc_id            = aws_vpc.this.id
  service_name      = "com.amazonaws.${var.region}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = aws_route_table.private[*].id
  policy            = var.endpoint_policies ? local.s3_endpoint_policy : null
  tags              = { Name = "${var.cluster_name}-s3" }

  lifecycle {
    precondition {
      condition     = data.aws_vpc_endpoint_service.s3.vpc_endpoint_policy_supported
      error_message = "AWS says S3's gateway endpoint takes no endpoint policy here: it would give full access whatever the policy says."
    }
  }
}

resource "aws_security_group" "endpoints" {
  name        = "${var.cluster_name}-endpoints"
  description = "The interface endpoints answer HTTPS from inside the VPC, and nothing else."
  vpc_id      = aws_vpc.this.id
  tags        = { Name = "${var.cluster_name}-endpoints" }
}

resource "aws_vpc_security_group_ingress_rule" "endpoints_https" {
  security_group_id = aws_security_group.endpoints.id
  cidr_ipv4         = var.vpc_cidr
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  description       = "HTTPS from the VPC"
}

resource "aws_vpc_endpoint" "interface" {
  for_each            = toset(local.interface_endpoints)
  vpc_id              = aws_vpc.this.id
  service_name        = "com.amazonaws.${var.region}.${each.value}"
  vpc_endpoint_type   = "Interface"
  subnet_ids          = aws_subnet.private[*].id
  security_group_ids  = [aws_security_group.endpoints.id]
  private_dns_enabled = true
  # An endpoint added to the list with no policy written for it is no plan
  # at all: the lookup fails.
  policy = var.endpoint_policies ? local.interface_endpoint_policies[each.value] : null
  tags   = { Name = "${var.cluster_name}-${each.value}" }

  lifecycle {
    precondition {
      condition     = data.aws_vpc_endpoint_service.interface[each.value].vpc_endpoint_policy_supported
      error_message = "AWS says the ${each.value} endpoint takes no endpoint policy here: it would give full access whatever the policy says."
    }
  }
}
