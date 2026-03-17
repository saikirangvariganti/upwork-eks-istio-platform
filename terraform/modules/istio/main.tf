################################################################################
# Istio Module — Service Mesh via Helm
################################################################################

resource "kubernetes_namespace" "istio_system" {
  metadata {
    name = "istio-system"

    labels = {
      "app.kubernetes.io/managed-by" = "terraform"
    }
  }
}

# ------------------------------------------------------------------------------
# Istio Base (CRDs)
# ------------------------------------------------------------------------------
resource "helm_release" "istio_base" {
  name       = "istio-base"
  repository = "https://istio-release.storage.googleapis.com/charts"
  chart      = "base"
  version    = var.istio_version
  namespace  = kubernetes_namespace.istio_system.metadata[0].name

  set {
    name  = "defaultRevision"
    value = "default"
  }
}

# ------------------------------------------------------------------------------
# Istiod (Control Plane)
# ------------------------------------------------------------------------------
resource "helm_release" "istiod" {
  name       = "istiod"
  repository = "https://istio-release.storage.googleapis.com/charts"
  chart      = "istiod"
  version    = var.istio_version
  namespace  = kubernetes_namespace.istio_system.metadata[0].name

  set {
    name  = "meshConfig.accessLogFile"
    value = "/dev/stdout"
  }

  set {
    name  = "meshConfig.accessLogEncoding"
    value = "JSON"
  }

  # Enforce strict mTLS across the mesh
  set {
    name  = "meshConfig.defaultConfig.holdApplicationUntilProxyStarts"
    value = "true"
  }

  set {
    name  = "global.proxy.resources.requests.cpu"
    value = "50m"
  }

  set {
    name  = "global.proxy.resources.requests.memory"
    value = "64Mi"
  }

  set {
    name  = "global.proxy.resources.limits.cpu"
    value = "200m"
  }

  set {
    name  = "global.proxy.resources.limits.memory"
    value = "256Mi"
  }

  # Enable Prometheus metrics scraping
  set {
    name  = "meshConfig.enablePrometheusMerge"
    value = "true"
  }

  depends_on = [helm_release.istio_base]
}

# ------------------------------------------------------------------------------
# Istio Ingress Gateway
# ------------------------------------------------------------------------------
resource "helm_release" "istio_ingress" {
  count = var.enable_ingress ? 1 : 0

  name       = "istio-ingressgateway"
  repository = "https://istio-release.storage.googleapis.com/charts"
  chart      = "gateway"
  version    = var.istio_version
  namespace  = kubernetes_namespace.istio_system.metadata[0].name

  set {
    name  = "service.type"
    value = "LoadBalancer"
  }

  set {
    name  = "service.annotations.service\\.beta\\.kubernetes\\.io/aws-load-balancer-type"
    value = "nlb"
  }

  set {
    name  = "service.annotations.service\\.beta\\.kubernetes\\.io/aws-load-balancer-scheme"
    value = "internet-facing"
  }

  depends_on = [helm_release.istiod]
}

# ------------------------------------------------------------------------------
# PeerAuthentication — Strict mTLS mesh-wide
# ------------------------------------------------------------------------------
resource "kubernetes_manifest" "strict_mtls" {
  manifest = {
    apiVersion = "security.istio.io/v1beta1"
    kind       = "PeerAuthentication"
    metadata = {
      name      = "default"
      namespace = "istio-system"
    }
    spec = {
      mtls = {
        mode = "STRICT"
      }
    }
  }

  depends_on = [helm_release.istiod]
}
