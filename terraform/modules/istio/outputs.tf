output "istio_namespace" {
  description = "Istio system namespace"
  value       = kubernetes_namespace.istio_system.metadata[0].name
}

output "istiod_release_name" {
  description = "Istiod Helm release name"
  value       = helm_release.istiod.name
}
