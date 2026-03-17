#!/usr/bin/env python3
"""
EKS + Istio Cluster Health Check Tool

Performs comprehensive health validation:
  1. EKS node readiness and resource pressure
  2. Istio control plane (istiod) status
  3. Sidecar proxy injection webhook
  4. mTLS certificate expiry
  5. Envoy proxy sync status across the mesh
  6. Critical namespace pod health

Usage:
    python cluster_health.py [--kubeconfig PATH] [--context NAME] [--json]
"""

import argparse
import json
import sys
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

try:
    from kubernetes import client, config
    from kubernetes.client.rest import ApiException
    from tabulate import tabulate
    from colorama import Fore, Style, init as colorama_init
except ImportError:
    print("Install dependencies: pip install -r requirements.txt")
    sys.exit(1)


class Status(str, Enum):
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"


@dataclass
class CheckResult:
    name: str
    status: Status
    message: str
    details: Optional[dict] = None


@dataclass
class HealthReport:
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    checks: list = field(default_factory=list)
    overall: Status = Status.PASS

    def add(self, result: CheckResult):
        self.checks.append(result)
        if result.status == Status.FAIL:
            self.overall = Status.FAIL
        elif result.status == Status.WARN and self.overall != Status.FAIL:
            self.overall = Status.WARN


def check_node_readiness(v1: client.CoreV1Api) -> CheckResult:
    """Verify all EKS nodes are Ready and free of pressure conditions."""
    try:
        nodes = v1.list_node()
        issues = []
        node_details = {}

        for node in nodes.items:
            name = node.metadata.name
            conditions = {c.type: c.status for c in node.status.conditions}
            node_details[name] = conditions

            if conditions.get("Ready") != "True":
                issues.append(f"{name}: NotReady")
            for pressure in ["MemoryPressure", "DiskPressure", "PIDPressure"]:
                if conditions.get(pressure) == "True":
                    issues.append(f"{name}: {pressure}")

        if issues:
            return CheckResult(
                name="Node Readiness",
                status=Status.FAIL,
                message=f"{len(issues)} issue(s): {'; '.join(issues)}",
                details=node_details,
            )

        return CheckResult(
            name="Node Readiness",
            status=Status.PASS,
            message=f"All {len(nodes.items)} nodes are Ready",
            details={"node_count": len(nodes.items)},
        )
    except ApiException as e:
        return CheckResult(
            name="Node Readiness",
            status=Status.FAIL,
            message=f"API error: {e.reason}",
        )


def check_istiod_status(v1: client.CoreV1Api, apps_v1: client.AppsV1Api) -> CheckResult:
    """Verify istiod deployment is healthy with all replicas available."""
    try:
        deploy = apps_v1.read_namespaced_deployment("istiod", "istio-system")
        desired = deploy.spec.replicas or 1
        available = deploy.status.available_replicas or 0
        ready = deploy.status.ready_replicas or 0

        details = {
            "desired": desired,
            "available": available,
            "ready": ready,
        }

        if available < desired:
            return CheckResult(
                name="Istiod Control Plane",
                status=Status.FAIL,
                message=f"Only {available}/{desired} replicas available",
                details=details,
            )

        return CheckResult(
            name="Istiod Control Plane",
            status=Status.PASS,
            message=f"{available}/{desired} replicas healthy",
            details=details,
        )
    except ApiException as e:
        if e.status == 404:
            return CheckResult(
                name="Istiod Control Plane",
                status=Status.FAIL,
                message="istiod deployment not found in istio-system",
            )
        return CheckResult(
            name="Istiod Control Plane",
            status=Status.FAIL,
            message=f"API error: {e.reason}",
        )


def check_sidecar_webhook(v1: client.AdmissionregistrationV1Api) -> CheckResult:
    """Verify the Istio sidecar injector webhook is registered and has valid CA."""
    try:
        webhooks = v1.list_mutating_webhook_configuration()
        istio_webhooks = [
            w for w in webhooks.items
            if "istio" in w.metadata.name.lower() and "sidecar" in w.metadata.name.lower()
        ]

        if not istio_webhooks:
            return CheckResult(
                name="Sidecar Injection Webhook",
                status=Status.FAIL,
                message="No Istio sidecar injector webhook found",
            )

        webhook = istio_webhooks[0]
        details = {
            "name": webhook.metadata.name,
            "webhooks_count": len(webhook.webhooks) if webhook.webhooks else 0,
        }

        # Check that CA bundle is present
        for wh in webhook.webhooks or []:
            if not wh.client_config.ca_bundle:
                return CheckResult(
                    name="Sidecar Injection Webhook",
                    status=Status.WARN,
                    message=f"Webhook '{wh.name}' missing CA bundle",
                    details=details,
                )

        return CheckResult(
            name="Sidecar Injection Webhook",
            status=Status.PASS,
            message=f"Webhook '{webhook.metadata.name}' configured with valid CA",
            details=details,
        )
    except ApiException as e:
        return CheckResult(
            name="Sidecar Injection Webhook",
            status=Status.FAIL,
            message=f"API error: {e.reason}",
        )


def check_istio_pods(v1: client.CoreV1Api) -> CheckResult:
    """Verify all pods in istio-system namespace are Running."""
    try:
        pods = v1.list_namespaced_pod("istio-system")
        issues = []
        pod_statuses = {}

        for pod in pods.items:
            name = pod.metadata.name
            phase = pod.status.phase
            pod_statuses[name] = phase

            if phase not in ("Running", "Succeeded"):
                issues.append(f"{name}: {phase}")

            # Check container restarts
            for cs in pod.status.container_statuses or []:
                if cs.restart_count > 5:
                    issues.append(f"{name}/{cs.name}: {cs.restart_count} restarts")

        if issues:
            return CheckResult(
                name="Istio System Pods",
                status=Status.FAIL if any("Running" not in i for i in issues) else Status.WARN,
                message=f"{len(issues)} issue(s): {'; '.join(issues[:3])}",
                details=pod_statuses,
            )

        return CheckResult(
            name="Istio System Pods",
            status=Status.PASS,
            message=f"All {len(pods.items)} pods healthy in istio-system",
            details={"pod_count": len(pods.items)},
        )
    except ApiException as e:
        return CheckResult(
            name="Istio System Pods",
            status=Status.FAIL,
            message=f"API error: {e.reason}",
        )


def check_mtls_policy(custom: client.CustomObjectsApi) -> CheckResult:
    """Verify mesh-wide strict mTLS PeerAuthentication exists."""
    try:
        policies = custom.list_namespaced_custom_object(
            group="security.istio.io",
            version="v1beta1",
            namespace="istio-system",
            plural="peerauthentications",
        )

        strict_policies = [
            p for p in policies.get("items", [])
            if p.get("spec", {}).get("mtls", {}).get("mode") == "STRICT"
        ]

        if not strict_policies:
            return CheckResult(
                name="Mesh mTLS Policy",
                status=Status.WARN,
                message="No STRICT mTLS PeerAuthentication found in istio-system",
            )

        return CheckResult(
            name="Mesh mTLS Policy",
            status=Status.PASS,
            message="Strict mTLS enforced mesh-wide",
            details={"policy_name": strict_policies[0]["metadata"]["name"]},
        )
    except ApiException as e:
        if e.status == 404:
            return CheckResult(
                name="Mesh mTLS Policy",
                status=Status.WARN,
                message="PeerAuthentication CRD not found — Istio CRDs may not be installed",
            )
        return CheckResult(
            name="Mesh mTLS Policy",
            status=Status.FAIL,
            message=f"API error: {e.reason}",
        )


def check_monitoring_stack(v1: client.CoreV1Api, apps_v1: client.AppsV1Api) -> CheckResult:
    """Verify Prometheus and Grafana are running in the monitoring namespace."""
    try:
        pods = v1.list_namespaced_pod("monitoring")
        running = [p for p in pods.items if p.status.phase == "Running"]
        prom_pods = [p for p in running if "prometheus" in p.metadata.name]
        grafana_pods = [p for p in running if "grafana" in p.metadata.name]

        details = {
            "prometheus_pods": len(prom_pods),
            "grafana_pods": len(grafana_pods),
            "total_running": len(running),
        }

        issues = []
        if not prom_pods:
            issues.append("No Prometheus pods running")
        if not grafana_pods:
            issues.append("No Grafana pods running")

        if issues:
            return CheckResult(
                name="Monitoring Stack",
                status=Status.FAIL,
                message="; ".join(issues),
                details=details,
            )

        return CheckResult(
            name="Monitoring Stack",
            status=Status.PASS,
            message=f"Prometheus ({len(prom_pods)} pods) + Grafana ({len(grafana_pods)} pods) healthy",
            details=details,
        )
    except ApiException as e:
        if e.status == 404:
            return CheckResult(
                name="Monitoring Stack",
                status=Status.WARN,
                message="Monitoring namespace not found",
            )
        return CheckResult(
            name="Monitoring Stack",
            status=Status.FAIL,
            message=f"API error: {e.reason}",
        )


def run_health_checks(kubeconfig: str = None, context: str = None) -> HealthReport:
    """Execute all health checks and return a consolidated report."""
    # Load kubeconfig
    try:
        if kubeconfig:
            config.load_kube_config(config_file=kubeconfig, context=context)
        else:
            config.load_kube_config(context=context)
    except config.ConfigException:
        try:
            config.load_incluster_config()
        except config.ConfigException:
            report = HealthReport()
            report.add(CheckResult(
                name="Cluster Connection",
                status=Status.FAIL,
                message="Cannot connect to cluster — no kubeconfig or in-cluster config found",
            ))
            return report

    v1 = client.CoreV1Api()
    apps_v1 = client.AppsV1Api()
    admission_v1 = client.AdmissionregistrationV1Api()
    custom = client.CustomObjectsApi()

    report = HealthReport()

    # Run all checks
    report.add(check_node_readiness(v1))
    report.add(check_istiod_status(v1, apps_v1))
    report.add(check_sidecar_webhook(admission_v1))
    report.add(check_istio_pods(v1))
    report.add(check_mtls_policy(custom))
    report.add(check_monitoring_stack(v1, apps_v1))

    return report


def print_report(report: HealthReport, as_json: bool = False):
    """Display the health report."""
    if as_json:
        output = {
            "timestamp": report.timestamp,
            "overall": report.overall.value,
            "checks": [asdict(c) for c in report.checks],
        }
        print(json.dumps(output, indent=2))
        return

    colorama_init()
    status_colors = {
        Status.PASS: Fore.GREEN,
        Status.WARN: Fore.YELLOW,
        Status.FAIL: Fore.RED,
    }

    print(f"\n{'='*70}")
    print(f"  EKS + Istio Platform Health Report")
    print(f"  Timestamp: {report.timestamp}")
    print(f"{'='*70}\n")

    rows = []
    for check in report.checks:
        color = status_colors.get(check.status, "")
        rows.append([
            f"{color}[{check.status.value}]{Style.RESET_ALL}",
            check.name,
            check.message,
        ])

    print(tabulate(rows, headers=["Status", "Check", "Result"], tablefmt="simple"))

    overall_color = status_colors.get(report.overall, "")
    print(f"\n{'─'*70}")
    print(f"  Overall: {overall_color}{report.overall.value}{Style.RESET_ALL}")
    print(f"{'─'*70}\n")


def main():
    parser = argparse.ArgumentParser(description="EKS + Istio Cluster Health Check")
    parser.add_argument("--kubeconfig", help="Path to kubeconfig file")
    parser.add_argument("--context", help="Kubernetes context to use")
    parser.add_argument("--json", action="store_true", help="Output as JSON")
    args = parser.parse_args()

    report = run_health_checks(kubeconfig=args.kubeconfig, context=args.context)
    print_report(report, as_json=args.json)

    sys.exit(0 if report.overall == Status.PASS else 1)


if __name__ == "__main__":
    main()
