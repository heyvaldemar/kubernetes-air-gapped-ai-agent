# The registry inside (ADR 18): this run's ECR repositories, which the nodes
# pull from through the endpoints, each under the cluster's name by the
# image's original path. The bundle is loaded into them after its signature
# and checksums verify (scripts/bundle.sh load); force_delete lets the run's
# destroy take the images too.
resource "aws_ecr_repository" "this" {
  for_each             = toset(var.images)
  name                 = "${var.cluster_name}/${each.value}"
  image_tag_mutability = "IMMUTABLE"
  force_delete         = true
}

# The endpoint check's plant (ADR 27): one repository of this account that is
# not under the run's path, holding busybox by the digest the run's own
# holds (scripts/aws.sh outside). The node's role may pull from any
# repository, since AWS's pull-only policy names "*", and so only the ECR
# endpoints' policy stands between the node and this one. tests/e2e/aws.sh
# asks the node to pull from it, and the pull must be refused.
resource "aws_ecr_repository" "outside" {
  name                 = "${var.cluster_name}-outside/docker.io/library/busybox"
  image_tag_mutability = "IMMUTABLE"
  force_delete         = true
}
