"""
Validation tests for the upwork-eks-istio-platform POC.

Tests validate:
  - Terraform configuration structure and required fields
  - ArgoCD Application manifests
  - Prometheus recording/alerting rules
  - AlertManager configuration
  - Istio VirtualService / DestinationRule correctness
  - Sample app Kubernetes manifests
  - Python scripts are syntactically valid
"""

import json
import os
import ast
import sys

import pytest
import yaml

# ──────────────────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────────────────

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read_yaml(path):
    """Read a YAML file and return parsed content (handles multi-doc)."""
    full_path = os.path.join(ROOT, path)
    with open(full_path, "r", encoding="utf-8") as f:
        docs = list(yaml.safe_load_all(f))
    return docs if len(docs) > 1 else docs[0]


def read_json(path):
    """Read a JSON file and return parsed content."""
    full_path = os.path.join(ROOT, path)
    with open(full_path, "r", encoding="utf-8") as f:
        return json.load(f)


def file_exists(path):
    """Check if a file exists relative to project root."""
    return os.path.exists(os.path.join(ROOT, path))


def read_text(path):
    """Read a file as text."""
    full_path = os.path.join(ROOT, path)
    with open(full_path, "r", encoding="utf-8") as f:
        return f.read()


# ──────────────────────────────────────────────────────────────────────────────
# Terraform Tests
# ──────────────────────────────────────────────────────────────────────────────

class TestTerraformStructure:
    """Validate Terraform file structure and content."""

    def test_root_files_exist(self):
        for f in ["terraform/main.tf", "terraform/variables.tf",
                   "terraform/outputs.tf", "terraform/providers.tf"]:
            assert file_exists(f), f"Missing Terraform file: {f}"

    def test_vpc_module_exists(self):
        for f in ["terraform/modules/vpc/main.tf",
                   "terraform/modules/vpc/variables.tf",
                   "terraform/modules/vpc/outputs.tf"]:
            assert file_exists(f), f"Missing VPC module file: {f}"

    def test_eks_module_exists(self):
        for f in ["terraform/modules/eks/main.tf",
                   "terraform/modules/eks/variables.tf",
                   "terraform/modules/eks/outputs.tf"]:
            assert file_exists(f), f"Missing EKS module file: {f}"

    def test_istio_module_exists(self):
        for f in ["terraform/modules/istio/main.tf",
                   "terraform/modules/istio/variables.tf",
                   "terraform/modules/istio/outputs.tf"]:
            assert file_exists(f), f"Missing Istio module file: {f}"

    def test_dev_tfvars_exists(self):
        assert file_exists("terraform/environments/dev/terraform.tfvars")

    def test_main_tf_references_all_modules(self):
        content = read_text("terraform/main.tf")
        assert 'module "vpc"' in content, "main.tf missing VPC module"
        assert 'module "eks"' in content, "main.tf missing EKS module"
        assert 'module "istio"' in content, "main.tf missing Istio module"

    def test_providers_tf_has_required_providers(self):
        content = read_text("terraform/providers.tf")
        assert "hashicorp/aws" in content, "Missing AWS provider"
        assert "hashicorp/kubernetes" in content, "Missing Kubernetes provider"
        assert "hashicorp/helm" in content, "Missing Helm provider"

    def test_s3_backend_configured(self):
        content = read_text("terraform/providers.tf")
        assert 'backend "s3"' in content, "S3 backend not configured"
        assert "dynamodb_table" in content, "DynamoDB state lock not configured"

    def test_eks_module_has_kms_encryption(self):
        content = read_text("terraform/modules/eks/main.tf")
        assert "aws_kms_key" in content, "EKS module missing KMS encryption"
        assert "encryption_config" in content, "EKS cluster missing encryption_config"

    def test_eks_module_has_irsa(self):
        content = read_text("terraform/modules/eks/main.tf")
        assert "aws_iam_openid_connect_provider" in content, "Missing OIDC provider for IRSA"

    def test_vpc_module_has_flow_logs(self):
        content = read_text("terraform/modules/vpc/main.tf")
        assert "aws_flow_log" in content, "VPC module missing flow logs"

    def test_istio_module_has_strict_mtls(self):
        content = read_text("terraform/modules/istio/main.tf")
        assert "STRICT" in content, "Istio module missing strict mTLS"
        assert "PeerAuthentication" in content, "Istio module missing PeerAuthentication"


# ──────────────────────────────────────────────────────────────────────────────
# ArgoCD Tests
# ──────────────────────────────────────────────────────────────────────────────

class TestArgoCD:
    """Validate ArgoCD application and project manifests."""

    def test_project_manifest_exists(self):
        assert file_exists("argocd/projects/platform-project.yaml")

    def test_project_has_rbac_roles(self):
        doc = read_yaml("argocd/projects/platform-project.yaml")
        assert doc["kind"] == "AppProject"
        roles = doc["spec"].get("roles", [])
        role_names = [r["name"] for r in roles]
        assert "platform-admin" in role_names, "Missing platform-admin role"
        assert "platform-viewer" in role_names, "Missing platform-viewer role"

    def test_project_restricts_destinations(self):
        doc = read_yaml("argocd/projects/platform-project.yaml")
        destinations = doc["spec"]["destinations"]
        namespaces = [d["namespace"] for d in destinations]
        assert "istio-system" in namespaces
        assert "monitoring" in namespaces
        assert "sample-app" in namespaces

    def test_app_manifests_exist(self):
        for f in ["argocd/apps/monitoring-stack.yaml",
                   "argocd/apps/sample-app.yaml",
                   "argocd/apps/istio-config.yaml"]:
            assert file_exists(f), f"Missing ArgoCD app: {f}"

    def test_apps_have_auto_sync(self):
        for app_file in ["argocd/apps/monitoring-stack.yaml",
                         "argocd/apps/sample-app.yaml"]:
            doc = read_yaml(app_file)
            assert doc["kind"] == "Application"
            sync_policy = doc["spec"]["syncPolicy"]
            assert "automated" in sync_policy, f"{app_file} missing automated sync"
            assert sync_policy["automated"].get("selfHeal") is True, \
                f"{app_file} missing selfHeal"
            assert sync_policy["automated"].get("prune") is True, \
                f"{app_file} missing prune"

    def test_apps_reference_correct_project(self):
        for app_file in ["argocd/apps/monitoring-stack.yaml",
                         "argocd/apps/sample-app.yaml",
                         "argocd/apps/istio-config.yaml"]:
            doc = read_yaml(app_file)
            assert doc["spec"]["project"] == "upwork-platform", \
                f"{app_file} references wrong project"

    def test_apps_have_retry_policy(self):
        for app_file in ["argocd/apps/monitoring-stack.yaml",
                         "argocd/apps/sample-app.yaml"]:
            doc = read_yaml(app_file)
            retry = doc["spec"]["syncPolicy"].get("retry")
            assert retry is not None, f"{app_file} missing retry policy"
            assert retry["limit"] >= 3, f"{app_file} retry limit too low"


# ──────────────────────────────────────────────────────────────────────────────
# Prometheus & Monitoring Tests
# ──────────────────────────────────────────────────────────────────────────────

class TestMonitoring:
    """Validate Prometheus rules, Grafana dashboards, and AlertManager config."""

    def test_recording_rules_file_exists(self):
        assert file_exists("monitoring/prometheus/istio-recording-rules.yaml")

    def test_alerting_rules_file_exists(self):
        assert file_exists("monitoring/prometheus/istio-alerting-rules.yaml")

    def test_recording_rules_have_required_metrics(self):
        doc = read_yaml("monitoring/prometheus/istio-recording-rules.yaml")
        assert doc["kind"] == "PrometheusRule"

        all_records = []
        for group in doc["spec"]["groups"]:
            for rule in group["rules"]:
                if "record" in rule:
                    all_records.append(rule["record"])

        # Key metrics for Istio observability
        required = [
            "istio:request_total:rate5m",
            "istio:request_duration_seconds:p99",
            "istio:request_error_rate:5m",
            "istio:request_success_rate:5m",
        ]
        for metric in required:
            assert metric in all_records, f"Missing recording rule: {metric}"

    def test_alerting_rules_have_required_alerts(self):
        doc = read_yaml("monitoring/prometheus/istio-alerting-rules.yaml")

        all_alerts = []
        for group in doc["spec"]["groups"]:
            for rule in group["rules"]:
                if "alert" in rule:
                    all_alerts.append(rule["alert"])

        required = ["HighErrorRate", "HighP99Latency", "IstiodDown"]
        for alert in required:
            assert alert in all_alerts, f"Missing alert: {alert}"

    def test_alerts_have_runbook_urls(self):
        doc = read_yaml("monitoring/prometheus/istio-alerting-rules.yaml")
        for group in doc["spec"]["groups"]:
            for rule in group["rules"]:
                if "alert" in rule:
                    severity = rule.get("labels", {}).get("severity")
                    if severity in ("critical", "warning"):
                        annotations = rule.get("annotations", {})
                        # At least critical alerts should have runbooks
                        if severity == "critical":
                            assert "runbook_url" in annotations, \
                                f"Alert '{rule['alert']}' (critical) missing runbook_url"

    def test_alertmanager_config_exists(self):
        assert file_exists("monitoring/alertmanager/alertmanager-config.yaml")

    def test_alertmanager_has_severity_routing(self):
        doc = read_yaml("monitoring/alertmanager/alertmanager-config.yaml")
        routes = doc["spec"]["route"]["routes"]
        severity_matchers = []
        for route in routes:
            for matcher in route.get("matchers", []):
                if matcher["name"] == "severity":
                    severity_matchers.append(matcher["value"])
        assert "critical" in severity_matchers, "Missing critical severity route"
        assert "warning" in severity_matchers, "Missing warning severity route"

    def test_alertmanager_has_pagerduty_for_critical(self):
        doc = read_yaml("monitoring/alertmanager/alertmanager-config.yaml")
        receivers = {r["name"]: r for r in doc["spec"]["receivers"]}
        assert "platform-critical" in receivers, "Missing platform-critical receiver"
        critical = receivers["platform-critical"]
        assert "pagerdutyConfigs" in critical, "Critical alerts missing PagerDuty"

    def test_grafana_dashboard_exists(self):
        assert file_exists("monitoring/grafana/dashboards/istio-mesh-overview.json")

    def test_grafana_dashboard_has_key_panels(self):
        dashboard = read_json("monitoring/grafana/dashboards/istio-mesh-overview.json")
        panel_titles = [p["title"] for p in dashboard["panels"]]
        assert any("Request Rate" in t for t in panel_titles), "Missing request rate panel"
        assert any("Error Rate" in t for t in panel_titles), "Missing error rate panel"
        assert any("Latency" in t for t in panel_titles), "Missing latency panel"

    def test_grafana_dashboard_has_template_variables(self):
        dashboard = read_json("monitoring/grafana/dashboards/istio-mesh-overview.json")
        var_names = [v["name"] for v in dashboard["templating"]["list"]]
        assert "namespace" in var_names, "Missing namespace template variable"
        assert "service" in var_names, "Missing service template variable"


# ──────────────────────────────────────────────────────────────────────────────
# Istio Config Tests
# ──────────────────────────────────────────────────────────────────────────────

class TestIstioConfig:
    """Validate Istio VirtualService, DestinationRule, and security policies."""

    def test_virtualservice_exists(self):
        assert file_exists("sample-app/istio-config/virtualservice.yaml")

    def test_destination_rule_exists(self):
        assert file_exists("sample-app/istio-config/destination-rule.yaml")

    def test_gateway_exists(self):
        assert file_exists("sample-app/istio-config/gateway.yaml")

    def test_virtualservice_has_canary_weights(self):
        doc = read_yaml("sample-app/istio-config/virtualservice.yaml")
        http_routes = doc["spec"]["http"]

        # Find the weighted route (not the header-match route)
        canary_route = None
        for route in http_routes:
            destinations = route.get("route", [])
            if len(destinations) == 2 and any("weight" in d for d in destinations):
                canary_route = route
                break

        assert canary_route is not None, "Missing canary weighted route"
        weights = {d["destination"]["subset"]: d["weight"]
                   for d in canary_route["route"]}
        assert weights.get("v1") == 90, f"v1 weight should be 90, got {weights.get('v1')}"
        assert weights.get("v2") == 10, f"v2 weight should be 10, got {weights.get('v2')}"
        assert sum(weights.values()) == 100, "Weights must sum to 100"

    def test_virtualservice_has_header_routing(self):
        doc = read_yaml("sample-app/istio-config/virtualservice.yaml")
        http_routes = doc["spec"]["http"]

        header_route = None
        for route in http_routes:
            match = route.get("match", [])
            for m in match:
                if "headers" in m:
                    header_route = route
                    break

        assert header_route is not None, "Missing header-based routing for blue-green"

    def test_virtualservice_has_retries(self):
        doc = read_yaml("sample-app/istio-config/virtualservice.yaml")
        for route in doc["spec"]["http"]:
            retries = route.get("retries")
            assert retries is not None, "Route missing retry configuration"
            assert retries["attempts"] >= 2, "Retry attempts should be >= 2"

    def test_destination_rule_has_circuit_breaker(self):
        doc = read_yaml("sample-app/istio-config/destination-rule.yaml")
        outlier = doc["spec"]["trafficPolicy"]["outlierDetection"]
        assert outlier["consecutive5xxErrors"] > 0, "Circuit breaker not configured"
        assert "baseEjectionTime" in outlier, "Missing ejection time"

    def test_destination_rule_has_subsets(self):
        doc = read_yaml("sample-app/istio-config/destination-rule.yaml")
        subsets = doc["spec"]["subsets"]
        subset_names = [s["name"] for s in subsets]
        assert "v1" in subset_names, "Missing v1 subset"
        assert "v2" in subset_names, "Missing v2 subset"

    def test_destination_rule_uses_istio_mutual(self):
        doc = read_yaml("sample-app/istio-config/destination-rule.yaml")
        tls_mode = doc["spec"]["trafficPolicy"]["tls"]["mode"]
        assert tls_mode == "ISTIO_MUTUAL", f"Expected ISTIO_MUTUAL, got {tls_mode}"

    def test_peer_authentication_is_strict(self):
        docs = read_yaml("sample-app/istio-config/peer-authentication.yaml")
        # Multi-doc: first is PeerAuthentication
        peer_auth = docs[0] if isinstance(docs, list) else docs
        assert peer_auth["spec"]["mtls"]["mode"] == "STRICT"

    def test_gateway_has_tls(self):
        doc = read_yaml("sample-app/istio-config/gateway.yaml")
        servers = doc["spec"]["servers"]
        https_server = [s for s in servers if s["port"]["protocol"] == "HTTPS"]
        assert len(https_server) > 0, "Gateway missing HTTPS server"
        assert https_server[0]["tls"]["mode"] == "SIMPLE", "HTTPS should use TLS"


# ──────────────────────────────────────────────────────────────────────────────
# Sample App Tests
# ──────────────────────────────────────────────────────────────────────────────

class TestSampleApp:
    """Validate Kubernetes manifests for the demo microservice."""

    def test_namespace_has_injection_label(self):
        doc = read_yaml("sample-app/base/namespace.yaml")
        labels = doc["metadata"]["labels"]
        assert labels.get("istio-injection") == "enabled", \
            "Namespace missing istio-injection=enabled label"

    def test_deployments_have_both_versions(self):
        docs = read_yaml("sample-app/base/deployment.yaml")
        if not isinstance(docs, list):
            docs = [docs]
        versions = set()
        for doc in docs:
            version = doc["spec"]["template"]["metadata"]["labels"].get("version")
            versions.add(version)
        assert "v1" in versions, "Missing v1 deployment"
        assert "v2" in versions, "Missing v2 deployment"

    def test_deployments_have_resource_limits(self):
        docs = read_yaml("sample-app/base/deployment.yaml")
        if not isinstance(docs, list):
            docs = [docs]
        for doc in docs:
            containers = doc["spec"]["template"]["spec"]["containers"]
            for container in containers:
                assert "resources" in container, \
                    f"Container {container['name']} missing resources"
                assert "limits" in container["resources"], \
                    f"Container {container['name']} missing resource limits"

    def test_deployments_have_health_probes(self):
        docs = read_yaml("sample-app/base/deployment.yaml")
        if not isinstance(docs, list):
            docs = [docs]
        for doc in docs:
            containers = doc["spec"]["template"]["spec"]["containers"]
            for container in containers:
                assert "livenessProbe" in container, \
                    f"{container['name']} missing livenessProbe"
                assert "readinessProbe" in container, \
                    f"{container['name']} missing readinessProbe"

    def test_deployments_have_sidecar_annotation(self):
        docs = read_yaml("sample-app/base/deployment.yaml")
        if not isinstance(docs, list):
            docs = [docs]
        for doc in docs:
            annotations = doc["spec"]["template"]["metadata"]["annotations"]
            assert annotations.get("sidecar.istio.io/inject") == "true"

    def test_service_account_defined(self):
        docs = read_yaml("sample-app/base/service.yaml")
        if not isinstance(docs, list):
            docs = [docs]
        kinds = [d["kind"] for d in docs]
        assert "ServiceAccount" in kinds, "Missing ServiceAccount definition"

    def test_v1_has_topology_spread(self):
        docs = read_yaml("sample-app/base/deployment.yaml")
        if not isinstance(docs, list):
            docs = [docs]
        v1_deploy = [d for d in docs if d["metadata"]["name"] == "echo-service-v1"][0]
        constraints = v1_deploy["spec"]["template"]["spec"].get(
            "topologySpreadConstraints", []
        )
        assert len(constraints) > 0, "v1 deployment missing topologySpreadConstraints"


# ──────────────────────────────────────────────────────────────────────────────
# Python Script Tests
# ──────────────────────────────────────────────────────────────────────────────

class TestPythonScripts:
    """Validate Python automation scripts are syntactically valid."""

    def test_cluster_health_script_is_valid_python(self):
        path = os.path.join(ROOT, "scripts", "cluster_health.py")
        with open(path, "r", encoding="utf-8") as f:
            source = f.read()
        # This will raise SyntaxError if invalid
        ast.parse(source)

    def test_mesh_troubleshoot_script_is_valid_python(self):
        path = os.path.join(ROOT, "scripts", "mesh_troubleshoot.py")
        with open(path, "r", encoding="utf-8") as f:
            source = f.read()
        ast.parse(source)

    def test_cluster_health_has_main_function(self):
        content = read_text("scripts/cluster_health.py")
        assert "def main(" in content, "cluster_health.py missing main()"
        assert "def run_health_checks(" in content, "Missing run_health_checks function"

    def test_mesh_troubleshoot_has_diagnostic_functions(self):
        content = read_text("scripts/mesh_troubleshoot.py")
        assert "def check_sidecar_injection(" in content
        assert "def check_mtls_config(" in content
        assert "def check_routing_conflicts(" in content

    def test_requirements_file_exists(self):
        assert file_exists("scripts/requirements.txt")
        content = read_text("scripts/requirements.txt")
        assert "kubernetes" in content, "Missing kubernetes dependency"
        assert "pyyaml" in content.lower() or "PyYAML" in content, \
            "Missing PyYAML dependency"


# ──────────────────────────────────────────────────────────────────────────────
# Project Structure Tests
# ──────────────────────────────────────────────────────────────────────────────

class TestProjectStructure:
    """Validate overall project structure and README."""

    def test_readme_exists(self):
        assert file_exists("README.md")

    def test_readme_mentions_key_technologies(self):
        content = read_text("README.md")
        for tech in ["EKS", "Istio", "ArgoCD", "Prometheus", "Grafana", "Terraform"]:
            assert tech in content, f"README missing mention of {tech}"

    def test_readme_has_quick_start(self):
        content = read_text("README.md")
        assert "Quick Start" in content or "quick start" in content.lower()

    def test_all_directories_exist(self):
        dirs = [
            "terraform", "terraform/modules/vpc", "terraform/modules/eks",
            "terraform/modules/istio", "argocd/projects", "argocd/apps",
            "monitoring/prometheus", "monitoring/grafana/dashboards",
            "monitoring/alertmanager", "scripts", "sample-app/base",
            "sample-app/istio-config", "tests",
        ]
        for d in dirs:
            full = os.path.join(ROOT, d)
            assert os.path.isdir(full), f"Missing directory: {d}"
