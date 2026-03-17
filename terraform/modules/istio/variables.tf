variable "istio_version" {
  description = "Istio Helm chart version"
  type        = string
}

variable "enable_ingress" {
  description = "Deploy Istio ingress gateway"
  type        = bool
  default     = true
}

variable "cluster_name" {
  description = "EKS cluster name"
  type        = string
}

variable "cluster_endpoint" {
  description = "EKS cluster endpoint"
  type        = string
}

variable "cluster_ca_cert" {
  description = "EKS cluster CA certificate"
  type        = string
}
