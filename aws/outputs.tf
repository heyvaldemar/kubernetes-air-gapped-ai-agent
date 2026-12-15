output "cluster_name" {
  value = aws_eks_cluster.this.name
}

output "registry" {
  description = "The registry inside: this account's ECR in the region."
  value       = "${data.aws_caller_identity.current.account_id}.dkr.ecr.${var.region}.amazonaws.com"
}

output "inside" {
  description = "The registry inside for scripts/inside.sh: this run's path in ECR."
  value       = "${data.aws_caller_identity.current.account_id}.dkr.ecr.${var.region}.amazonaws.com/${var.cluster_name}"
}

output "repositories" {
  value = { for k, r in aws_ecr_repository.this : k => r.repository_url }
}

output "outside" {
  description = "The endpoint check's plant: a repository of this account outside the run's path."
  value       = aws_ecr_repository.outside.repository_url
}

output "eks_addon_registry" {
  description = "EKS's own registry in the region, where the add-ons' images come from."
  value       = "${var.eks_addon_registry_account}.dkr.ecr.${var.region}.amazonaws.com"
}

output "endpoint_policies" {
  value = var.endpoint_policies
}

output "vpc_id" {
  value = aws_vpc.this.id
}

output "dns_firewall" {
  value = var.dns_firewall
}

output "gpu_zones" {
  description = "The zones the GPU node group asks EC2 in, when the run has one: the two private subnets' and every other that offers its types."
  value       = var.gpu ? concat(local.azs, local.gpu_azs) : []
}
