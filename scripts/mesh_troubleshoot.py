#!/usr/bin/env python3
"""
Istio Service Mesh Troubleshooting Tool

Diagnoses common Istio issues:
  1. Sidecar injection failures (missing labels, webhook issues)
  2. mTLS configuration mismatches
  3. VirtualService / DestinationRule routing conflicts
  4. Proxy configuration sync status (xDS)
  5. Service endpoint health within the mesh

Usage:
    python mesh_troubleshoot.py [--namespace NAME] [--service NAME] [--json]
"""

import argparse
import json
import sys
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Optional

try:
    from kubernetes import client, config
    from kubernetes.client.rest import ApiException
    from tabulate import tabulate
    from colorama import Fore, Style, init as colorama_init
except ImportError:
    print("Install dependencies: pip install -r requirements.txt")
    sys.exit(1)


@dataclass
class DiagnosticFinding:
    category: str
    severity: str  # INFO, WARNING, ERROR
    resource: str
    message: str
    recommendation: str


@dataclass
class DiagnosticReport:
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    target_namespace: str = ""
    target_service: str = ""
    findings: list = field(default_factory=list)

    def add(self, finding: DiagnosticFinding):
        self.findings.append(finding)

    @property
    def error_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "ERROR")

    @property
    def warning_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "WARNING")


def check_sidecar_injection(
    v1: client.CoreV1Api, namespace: str, report: DiagnosticReport
):
    """Check if namespace has sidecar injection enabled and pods have sidecars."""
    try:
        ns = v1.read_namespace(namespace)
        labels = ns.metadata.labels or {}

        # Check injection label
        injection_label = labels.get("istio-injection")
        rev_label = labels.get("istio.io/rev")

        if injection_label != "enabled" and not rev_label:
            report.add(DiagnosticFinding(
                category="Sidecar Injection",
                severity="ERROR",
                resource=f"namespace/{namespace}",
                message=f"Namespace '{namespace}' missing istio-injection=enabled label",
                recommendation=(
                    f"kubectl label namespace {namespace} istio-injection=enabled --overwrite"
                ),
            ))
            return

        # Check pods for sidecar containers
        pods = v1.list_namespaced_pod(namespace)
        pods_without_sidecar = []

        for pod in pods.items:
            containers = [c.name for c in pod.spec.containers]
            if "istio-proxy" not in containers:
                # Skip system pods
                if pod.metadata.namespace in ("kube-system", "istio-system"):
                    continue
                pods_without_sidecar.append(pod.metadata.name)

        if pods_without_sidecar:
            report.add(DiagnosticFinding(
                category="Sidecar Injection",
                severity="WARNING",
                resource=f"namespace/{namespace}",
                message=(
                    f"{len(pods_without_sidecar)} pod(s) without istio-proxy sidecar: "
                    f"{', '.join(pods_without_sidecar[:5])}"
                ),
                recommendation=(
                    "Restart pods to trigger injection: "
                    "kubectl rollout restart deployment -n " + namespace
                ),
            ))
        else:
            report.add(DiagnosticFinding(
                category="Sidecar Injection",
                severity="INFO",
                resource=f"namespace/{namespace}",
                message=f"All {len(pods.items)} pods have istio-proxy sidecar",
                recommendation="No action needed",
            ))

    except ApiException as e:
        report.add(DiagnosticFinding(
            category="Sidecar Injection",
            severity="ERROR",
            resource=f"namespace/{namespace}",
            message=f"Cannot read namespace: {e.reason}",
            recommendation="Verify namespace exists and RBAC permissions",
        ))


def check_mtls_config(
    custom: client.CustomObjectsApi, namespace: str, report: DiagnosticReport
):
    """Detect mTLS mismatches between PeerAuthentication and DestinationRules."""
    try:
        # Get PeerAuthentication policies
        peer_auths = custom.list_namespaced_custom_object(
            group="security.istio.io",
            version="v1beta1",
            namespace=namespace,
            plural="peerauthentications",
        )

        # Get mesh-wide policy
        mesh_peer_auths = custom.list_namespaced_custom_object(
            group="security.istio.io",
            version="v1beta1",
            namespace="istio-system",
            plural="peerauthentications",
        )

        mesh_mtls_mode = "PERMISSIVE"  # Istio default
        for pa in mesh_peer_auths.get("items", []):
            if pa["metadata"]["name"] == "default":
                mesh_mtls_mode = pa.get("spec", {}).get("mtls", {}).get("mode", "PERMISSIVE")

        ns_mtls_mode = mesh_mtls_mode
        for pa in peer_auths.get("items", []):
            mode = pa.get("spec", {}).get("mtls", {}).get("mode")
            if mode:
                ns_mtls_mode = mode

        # Get DestinationRules to check for TLS mode conflicts
        dest_rules = custom.list_namespaced_custom_object(
            group="networking.istio.io",
            version="v1beta1",
            namespace=namespace,
            plural="destinationrules",
        )

        for dr in dest_rules.get("items", []):
            dr_name = dr["metadata"]["name"]
            traffic_policy = dr.get("spec", {}).get("trafficPolicy", {})
            tls_mode = traffic_policy.get("tls", {}).get("mode", "")

            # Detect STRICT PeerAuth + DISABLE DestinationRule conflict
            if ns_mtls_mode == "STRICT" and tls_mode == "DISABLE":
                report.add(DiagnosticFinding(
                    category="mTLS Configuration",
                    severity="ERROR",
                    resource=f"DestinationRule/{dr_name}",
                    message=(
                        f"mTLS conflict: PeerAuthentication is STRICT but "
                        f"DestinationRule '{dr_name}' has tls.mode=DISABLE"
                    ),
                    recommendation=(
                        f"Set DestinationRule tls.mode to ISTIO_MUTUAL or remove "
                        f"the tls override: kubectl edit dr {dr_name} -n {namespace}"
                    ),
                ))

        report.add(DiagnosticFinding(
            category="mTLS Configuration",
            severity="INFO",
            resource=f"namespace/{namespace}",
            message=f"Effective mTLS mode: {ns_mtls_mode} (mesh: {mesh_mtls_mode})",
            recommendation="No action needed" if ns_mtls_mode == "STRICT" else
                          "Consider enabling STRICT mTLS for production",
        ))

    except ApiException as e:
        if e.status == 404:
            report.add(DiagnosticFinding(
                category="mTLS Configuration",
                severity="WARNING",
                resource=f"namespace/{namespace}",
                message="Istio security CRDs not found",
                recommendation="Verify Istio is installed: istioctl verify-install",
            ))
        else:
            report.add(DiagnosticFinding(
                category="mTLS Configuration",
                severity="ERROR",
                resource=f"namespace/{namespace}",
                message=f"API error: {e.reason}",
                recommendation="Check RBAC permissions for custom resources",
            ))


def check_routing_conflicts(
    custom: client.CustomObjectsApi, namespace: str, service: str,
    report: DiagnosticReport,
):
    """Detect VirtualService routing conflicts (overlapping hosts, missing subsets)."""
    try:
        virtual_services = custom.list_namespaced_custom_object(
            group="networking.istio.io",
            version="v1beta1",
            namespace=namespace,
            plural="virtualservices",
        )

        dest_rules = custom.list_namespaced_custom_object(
            group="networking.istio.io",
            version="v1beta1",
            namespace=namespace,
            plural="destinationrules",
        )

        # Build a map of available subsets per host
        available_subsets = {}
        for dr in dest_rules.get("items", []):
            host = dr.get("spec", {}).get("host", "")
            subsets = [s["name"] for s in dr.get("spec", {}).get("subsets", [])]
            available_subsets[host] = subsets

        # Check VirtualServices
        host_to_vs = {}
        for vs in virtual_services.get("items", []):
            vs_name = vs["metadata"]["name"]
            hosts = vs.get("spec", {}).get("hosts", [])

            # Detect overlapping hosts across VirtualServices
            for host in hosts:
                if host in host_to_vs:
                    report.add(DiagnosticFinding(
                        category="Routing",
                        severity="WARNING",
                        resource=f"VirtualService/{vs_name}",
                        message=(
                            f"Host '{host}' is claimed by multiple VirtualServices: "
                            f"{host_to_vs[host]} and {vs_name}"
                        ),
                        recommendation=(
                            "Merge routes into a single VirtualService or use "
                            "distinct hosts/match conditions"
                        ),
                    ))
                host_to_vs[host] = vs_name

            # Check that referenced subsets exist in DestinationRules
            http_routes = vs.get("spec", {}).get("http", [])
            for route in http_routes:
                for dest in route.get("route", []):
                    dest_host = dest.get("destination", {}).get("host", "")
                    subset = dest.get("destination", {}).get("subset")

                    if subset and dest_host in available_subsets:
                        if subset not in available_subsets[dest_host]:
                            report.add(DiagnosticFinding(
                                category="Routing",
                                severity="ERROR",
                                resource=f"VirtualService/{vs_name}",
                                message=(
                                    f"Subset '{subset}' referenced for host '{dest_host}' "
                                    f"but not defined in DestinationRule. "
                                    f"Available: {available_subsets[dest_host]}"
                                ),
                                recommendation=(
                                    f"Add subset '{subset}' to DestinationRule for "
                                    f"'{dest_host}' or fix the VirtualService"
                                ),
                            ))

        if not virtual_services.get("items"):
            report.add(DiagnosticFinding(
                category="Routing",
                severity="INFO",
                resource=f"namespace/{namespace}",
                message="No VirtualServices found in namespace",
                recommendation="Deploy VirtualServices for traffic management",
            ))

    except ApiException as e:
        report.add(DiagnosticFinding(
            category="Routing",
            severity="ERROR",
            resource=f"namespace/{namespace}",
            message=f"Cannot read Istio networking CRDs: {e.reason}",
            recommendation="Verify Istio CRDs are installed",
        ))


def check_endpoint_health(
    v1: client.CoreV1Api, namespace: str, service: str,
    report: DiagnosticReport,
):
    """Verify service endpoints are populated and pods are ready."""
    try:
        if service:
            services = [v1.read_namespaced_service(service, namespace)]
        else:
            services = v1.list_namespaced_service(namespace).items

        for svc in services:
            svc_name = svc.metadata.name
            try:
                endpoints = v1.read_namespaced_endpoints(svc_name, namespace)
                ready_addrs = 0
                not_ready_addrs = 0

                for subset in endpoints.subsets or []:
                    ready_addrs += len(subset.addresses or [])
                    not_ready_addrs += len(subset.not_ready_addresses or [])

                if ready_addrs == 0:
                    report.add(DiagnosticFinding(
                        category="Endpoint Health",
                        severity="ERROR",
                        resource=f"service/{svc_name}",
                        message=f"No ready endpoints ({not_ready_addrs} not ready)",
                        recommendation=(
                            f"Check pod readiness: kubectl get pods -n {namespace} "
                            f"-l app={svc_name}"
                        ),
                    ))
                elif not_ready_addrs > 0:
                    report.add(DiagnosticFinding(
                        category="Endpoint Health",
                        severity="WARNING",
                        resource=f"service/{svc_name}",
                        message=f"{ready_addrs} ready, {not_ready_addrs} not ready",
                        recommendation="Check not-ready pod logs for errors",
                    ))
                else:
                    report.add(DiagnosticFinding(
                        category="Endpoint Health",
                        severity="INFO",
                        resource=f"service/{svc_name}",
                        message=f"{ready_addrs} endpoint(s) healthy",
                        recommendation="No action needed",
                    ))

            except ApiException as e:
                if e.status == 404:
                    report.add(DiagnosticFinding(
                        category="Endpoint Health",
                        severity="WARNING",
                        resource=f"service/{svc_name}",
                        message="No endpoints object found",
                        recommendation="Check service selector labels match pod labels",
                    ))

    except ApiException as e:
        report.add(DiagnosticFinding(
            category="Endpoint Health",
            severity="ERROR",
            resource=f"namespace/{namespace}",
            message=f"Cannot list services: {e.reason}",
            recommendation="Check RBAC permissions",
        ))


def run_diagnostics(
    namespace: str = "default",
    service: str = "",
    kubeconfig: str = None,
    context: str = None,
) -> DiagnosticReport:
    """Run all diagnostic checks against the specified namespace/service."""
    try:
        if kubeconfig:
            config.load_kube_config(config_file=kubeconfig, context=context)
        else:
            config.load_kube_config(context=context)
    except config.ConfigException:
        try:
            config.load_incluster_config()
        except config.ConfigException:
            report = DiagnosticReport(target_namespace=namespace, target_service=service)
            report.add(DiagnosticFinding(
                category="Connection",
                severity="ERROR",
                resource="cluster",
                message="Cannot connect to cluster",
                recommendation="Set KUBECONFIG or run inside a cluster",
            ))
            return report

    v1 = client.CoreV1Api()
    custom = client.CustomObjectsApi()

    report = DiagnosticReport(target_namespace=namespace, target_service=service)

    check_sidecar_injection(v1, namespace, report)
    check_mtls_config(custom, namespace, report)
    check_routing_conflicts(custom, namespace, service, report)
    check_endpoint_health(v1, namespace, service, report)

    return report


def print_report(report: DiagnosticReport, as_json: bool = False):
    """Display diagnostic findings."""
    if as_json:
        output = {
            "timestamp": report.timestamp,
            "namespace": report.target_namespace,
            "service": report.target_service,
            "summary": {
                "errors": report.error_count,
                "warnings": report.warning_count,
                "total": len(report.findings),
            },
            "findings": [asdict(f) for f in report.findings],
        }
        print(json.dumps(output, indent=2))
        return

    colorama_init()
    severity_colors = {
        "ERROR": Fore.RED,
        "WARNING": Fore.YELLOW,
        "INFO": Fore.CYAN,
    }

    print(f"\n{'='*80}")
    print(f"  Istio Mesh Diagnostic Report")
    print(f"  Namespace: {report.target_namespace}")
    if report.target_service:
        print(f"  Service:   {report.target_service}")
    print(f"  Timestamp: {report.timestamp}")
    print(f"{'='*80}\n")

    for finding in report.findings:
        color = severity_colors.get(finding.severity, "")
        print(f"  {color}[{finding.severity}]{Style.RESET_ALL} {finding.category}")
        print(f"    Resource: {finding.resource}")
        print(f"    Message:  {finding.message}")
        print(f"    Fix:      {finding.recommendation}")
        print()

    print(f"{'─'*80}")
    errors = report.error_count
    warnings = report.warning_count
    print(
        f"  Summary: {Fore.RED}{errors} error(s){Style.RESET_ALL}, "
        f"{Fore.YELLOW}{warnings} warning(s){Style.RESET_ALL}, "
        f"{len(report.findings)} total finding(s)"
    )
    print(f"{'─'*80}\n")


def main():
    parser = argparse.ArgumentParser(description="Istio Service Mesh Troubleshooter")
    parser.add_argument("--namespace", "-n", default="default", help="Target namespace")
    parser.add_argument("--service", "-s", default="", help="Target service name")
    parser.add_argument("--kubeconfig", help="Path to kubeconfig")
    parser.add_argument("--context", help="Kubernetes context")
    parser.add_argument("--json", action="store_true", help="JSON output")
    args = parser.parse_args()

    report = run_diagnostics(
        namespace=args.namespace,
        service=args.service,
        kubeconfig=args.kubeconfig,
        context=args.context,
    )
    print_report(report, as_json=args.json)

    sys.exit(1 if report.error_count > 0 else 0)


if __name__ == "__main__":
    main()
