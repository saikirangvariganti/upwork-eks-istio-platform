# upwork-eks-istio-platform

A production-grade Kubernetes platform toolkit demonstrating EKS cluster provisioning with Istio service mesh, GitOps-driven deployments via ArgoCD, and comprehensive Prometheus/Grafana observability — aligned with Upwork's platform engineering stack.

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────┐
│                        AWS Account                               │
│  ┌───────────────────────────────────────────────────────────┐  │
│  │                    VPC (10.0.0.0/16)                       │  │
│  │  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐       │  │
│  │  │ Private Sub  │  │ Private Sub  │  │ Public Sub   │       │  │
│  │  │  AZ-a        │  │  AZ-b        │  │ (NAT/ALB)   │       │  │
│  │  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘       │  │
│  │         │                 │                 │               │  │
│  │  ┌──────┴─────────────────┴─────────────────┴───────┐      │  │
│  │  │              EKS Cluster (v1.29)                   │      │  │
│  │  │  ┌──────────────────────────────────────────────┐ │      │  │
│  │  │  │            Istio Service Mesh                 │ │      │  │
│  │  │  │  ┌────────┐  ┌────────┐  ┌──────────────┐   │ │      │  │
│  │  │  │  │Istiod  │  │Ingress │  │ Sidecar      │   │ │      │  │
│  │  │  │  │Control │  │Gateway │  │ Proxies      │   │ │      │  │
│  │  │  │  │ Plane  │  │        │  │ (Envoy)      │   │ │      │  │
│  │  │  │  └────────┘  └────────┘  └──────────────┘   │ │      │  │
│  │  │  └──────────────────────────────────────────────┘ │      │  │
│  │  │                                                    │      │  │
│  │  │  ┌─────────┐  ┌────────────┐  ┌───────────────┐  │      │  │
│  │  │  │ ArgoCD  │  │ Prometheus │  │ Grafana       │  │      │  │
│  │  │  │ GitOps  │  │ + Alert    │  │ Dashboards    │  │      │  │
│  │  │  │         │  │   Manager  │  │               │  │      │  │
│  │  │  └─────────┘  └────────────┘  └───────────────┘  │      │  │
│  │  └────────────────────────────────────────────────────┘      │  │
│  └───────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────┘
```

## Project Structure

```
.
├── terraform/                  # Infrastructure as Code
│   ├── main.tf                 # Root module composition
│   ├── variables.tf            # Input variables
│   ├── outputs.tf              # Output values
│   ├── providers.tf            # Provider configuration
│   ├── modules/
│   │   ├── vpc/                # VPC with public/private subnets
│   │   ├── eks/                # EKS cluster + managed node groups
│   │   └── istio/              # Istio mesh installation via Helm
│   └── environments/
│       └── dev/                # Dev environment tfvars
├── argocd/                     # GitOps Configuration
│   ├── projects/               # ArgoCD AppProjects (RBAC boundaries)
│   └── apps/                   # ArgoCD Application manifests
├── monitoring/                 # Observability Stack
│   ├── prometheus/             # Recording & alerting rules
│   ├── grafana/dashboards/     # Istio mesh + platform dashboards
│   └── alertmanager/           # Alert routing configuration
├── scripts/                    # Platform Automation
│   ├── cluster_health.py       # EKS + Istio health checks
│   ├── mesh_troubleshoot.py    # Service mesh diagnostics
│   └── requirements.txt        # Python dependencies
├── sample-app/                 # Demo Microservice
│   ├── base/                   # Kubernetes Deployment + Service
│   └── istio-config/           # VirtualService, DestinationRule (canary/blue-green)
└── tests/
    └── test_platform.py        # Validation tests for all configs
```

## Key Components

### 1. Terraform EKS + Istio Module
Provisions a production-ready EKS cluster with:
- VPC with isolated private subnets across 2 AZs
- Managed node groups with configurable instance types
- IRSA (IAM Roles for Service Accounts) for pod-level AWS access
- Istio control plane deployed via Helm with mTLS enforced

### 2. ArgoCD GitOps Pipeline
- **AppProject** with namespace and source restrictions
- **Application manifests** for monitoring stack, sample app, and Istio config
- Automated sync with self-heal and prune enabled

### 3. Prometheus/Grafana Observability
- Custom Istio mesh metrics (request latency p99, error rates, throughput)
- Alerting rules for SLO breaches (availability, latency budgets)
- Alert Manager routing with PagerDuty/Slack integration
- Pre-built Grafana dashboard for Istio mesh overview

### 4. Python Automation Scripts
- **cluster_health.py** — Validates EKS node readiness, Istio control plane status, certificate expiry, and proxy sync
- **mesh_troubleshoot.py** — Diagnoses common Istio issues: sidecar injection failures, mTLS mismatches, routing conflicts

### 5. Sample Microservice with Istio Routing
- Canary deployment with 90/10 traffic split
- Blue-green deployment pattern via VirtualService header routing
- DestinationRule with circuit breaking and outlier detection

## Quick Start

```bash
# 1. Provision infrastructure
cd terraform
terraform init
terraform plan -var-file=environments/dev/terraform.tfvars
terraform apply -var-file=environments/dev/terraform.tfvars

# 2. Configure kubectl
aws eks update-kubeconfig --name upwork-platform-dev --region us-west-2

# 3. Deploy via ArgoCD
kubectl apply -f argocd/projects/
kubectl apply -f argocd/apps/

# 4. Run health checks
pip install -r scripts/requirements.txt
python scripts/cluster_health.py

# 5. Run tests
pytest tests/ -v
```

## Technologies

| Category | Tools |
|----------|-------|
| **Cloud** | AWS (VPC, IAM, EC2, ELB, Route53, KMS, CloudWatch, CloudTrail) |
| **Orchestration** | EKS (Kubernetes 1.29), Istio Service Mesh |
| **GitOps** | ArgoCD, Terraform |
| **Observability** | Prometheus, Grafana, Alert Manager, CloudWatch |
| **Scripting** | Python 3.11, Bash |
| **IaC** | Terraform 1.7+, Helm 3 |

## Author

**Sai Kiran Goud Variganti**
- GitHub: [saikirangvariganti](https://github.com/saikirangvariganti)
- LinkedIn: [linkedin.com/in/saikirangvariganti](https://linkedin.com/in/saikirangvariganti)
