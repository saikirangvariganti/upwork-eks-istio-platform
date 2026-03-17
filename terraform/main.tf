################################################################################
# Root Module — EKS + Istio Platform
################################################################################

locals {
  cluster_name = "${var.cluster_name}-${var.environment}"
  azs          = slice(data.aws_availability_zones.available.names, 0, 2)
}

data "aws_availability_zones" "available" {
  state = "available"
}

data "aws_caller_identity" "current" {}

# ------------------------------------------------------------------------------
# VPC
# ------------------------------------------------------------------------------
module "vpc" {
  source = "./modules/vpc"

  cluster_name         = local.cluster_name
  vpc_cidr             = var.vpc_cidr
  private_subnet_cidrs = var.private_subnet_cidrs
  public_subnet_cidrs  = var.public_subnet_cidrs
  availability_zones   = local.azs
  environment          = var.environment
}

# ------------------------------------------------------------------------------
# EKS Cluster
# ------------------------------------------------------------------------------
module "eks" {
  source = "./modules/eks"

  cluster_name       = local.cluster_name
  cluster_version    = var.cluster_version
  vpc_id             = module.vpc.vpc_id
  private_subnet_ids = module.vpc.private_subnet_ids
  node_instance_types = var.node_instance_types
  node_desired_size  = var.node_desired_size
  node_min_size      = var.node_min_size
  node_max_size      = var.node_max_size
  environment        = var.environment
}

# ------------------------------------------------------------------------------
# Istio Service Mesh
# ------------------------------------------------------------------------------
module "istio" {
  source = "./modules/istio"

  istio_version        = var.istio_version
  enable_ingress       = var.enable_istio_ingress
  cluster_name         = module.eks.cluster_name
  cluster_endpoint     = module.eks.cluster_endpoint
  cluster_ca_cert      = module.eks.cluster_ca_certificate

  depends_on = [module.eks]
}
