"""Generates the self-contained HTML report(s) and JSON/CSV exports.

No external CDN dependencies — all CSS/JS is inlined so the reports open
offline in any modern browser, matching the philosophy of the reference
Azure-Tenant-Assessment project.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import logging
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import __version__, charts
from .collector import TenantSnapshot
from .findings import CONTROL_WEIGHTS, FindingCollector, Pillar
from .history import build_history_comparison
from .roadmap import build_action_plan
from .stakeholder_summary import build_stakeholder_summary

logger = logging.getLogger("fabric_assessment.report")


def _add_score_confidence(scorecard: dict, snapshot: TenantSnapshot) -> None:
    status = snapshot.collection_status

    def source_ok(name: str) -> bool:
        return status.get(name, {}).get("status") == "success"

    has_capacity_events = any(
        capacity.get("cu_trend")
        or (capacity.get("capacity_events") or {}).get("summary_event_count")
        for capacity in snapshot.capacities
    )
    evaluable = {
        "CAP-ADMIN": source_ok("capacities"),
        "CAP-OVERLOAD": has_capacity_events,
        "CAP-THROTTLING": has_capacity_events,
        "CAP-UTILIZATION": has_capacity_events,
        "CAP-WORKLOAD-BALANCE": has_capacity_events,
        "CAP-AUTOSCALE": source_ok("capacities"),
        "WS-CAPACITY": source_ok("workspaces"),
        "WS-ADMIN-COUNT": source_ok("workspaces"),
        "WS-LIFECYCLE": source_ok("workspaces"),
        "WS-NAMING": source_ok("workspaces"),
        "WS-DOMAINS": source_ok("workspaces") and source_ok("domains"),
        "SEC-ADMIN-MODEL": source_ok("workspaces"),
        "SEC-LABELING": source_ok("workspaces"),
        "SEC-EXTERNAL": source_ok("tenant_settings"),
        "CON-GATEWAY-HEALTH": source_ok("gateways"),
        "CON-RESILIENCE": source_ok("gateways"),
        "GOV-BASELINE": source_ok("tenant_settings"),
        "GOV-AUDIT": source_ok("activity_events"),
        "GOV-GIT": source_ok("git_connections"),
        "GOV-PIPELINES": source_ok("deployment_pipelines"),
        "TECH-REFRESH-RELIABILITY": (
            snapshot.technical_assessment_enabled and source_ok("refreshables")
        ),
        "TECH-REFRESH-DURATION": (
            snapshot.technical_assessment_enabled and source_ok("refreshables")
        ),
        "TECH-STALE": (
            snapshot.technical_assessment_enabled and source_ok("refreshables")
        ),
        "TECH-SIZE": (
            snapshot.technical_assessment_enabled and source_ok("refreshables")
        ),
    }
    evaluated_weight = 0
    unavailable_controls = []
    for control in scorecard["controls"]:
        has_actionable_evidence = control["status"] in {"critical", "warning"}
        if has_actionable_evidence or evaluable.get(control["control_id"], False):
            evaluated_weight += control["weight"]
            continue
        control["status"] = "not_evaluable"
        control["score"] = None
        unavailable_controls.append(
            {
                "control_id": control["control_id"],
                "control": control["control"],
                "pillar": control["pillar"],
                "weight": control["weight"],
            }
        )

    total_weight = sum(weight for _, weight, _ in CONTROL_WEIGHTS.values())
    scorecard["confidence_percent"] = round(100 * evaluated_weight / total_weight)
    scorecard["evaluated_weight"] = evaluated_weight
    scorecard["unavailable_controls"] = unavailable_controls


def _collection_limitations(collection_status: dict[str, dict]) -> list[dict[str, str]]:
    labels = {
        "capacity_workloads": (
            "Workloads de capacidad",
            "No disponibles con la identidad utilizada; el inventario de capacidades sí fue recolectado.",
        ),
        "capacity_events": (
            "Eventos de capacidad",
            "No se encontraron eventos compatibles asociados a las capacidades del tenant; verifica el período y los IDs de capacidad del archivo.",
        ),
        "capacity_metrics": (
            "Métricas de capacidad",
            "La consulta directa al semantic model es experimental o no estuvo disponible. "
            "Capacity Events sigue siendo la fuente soportada para CU% y throttling histórico.",
        ),
        "workspaces": (
            "Contenido de workspaces",
            "Algunos workspaces se evaluaron mediante Power BI Admin API; los items nativos de Fabric pueden no estar completos.",
        ),
        "gateway_datasources": (
            "Datasources de gateways",
            "No se detectaron gateways o no hay datasources visibles para la identidad utilizada.",
        ),
    }
    limitations: list[dict[str, str]] = []
    for name, details in collection_status.items():
        if details.get("status") == "success":
            continue
        label, message = labels.get(
            name,
            (name.replace("_", " ").capitalize(), "La fuente no estuvo disponible para esta ejecución."),
        )
        if details.get("status") == "failed":
            message = "La fuente no pudo consultarse. Revisa el detalle técnico en Assessment_Data.json."
        limitations.append({"name": label, "status": details.get("status", "unknown"), "message": message})
    return limitations


def _deleted_workspace_inventory(workspaces: list[dict]) -> list[dict]:
    inventory = []
    for workspace in workspaces:
        if str(workspace.get("state", "")).lower() != "deleted":
            continue
        items = workspace.get("items", [])
        inventory.append(
            {
                "name": workspace.get("name") or "Sin nombre",
                "id": workspace.get("id") or "—",
                "capacity_id": workspace.get("capacityId") or "No asignada",
                "item_count": len(items),
                "items": [
                    {
                        "name": item.get("displayName") or item.get("name") or "Sin nombre",
                        "type": item.get("type") or "Unknown",
                        "id": item.get("id") or "—",
                    }
                    for item in items
                ],
                "items_source": workspace.get("items_source") or "fabric",
            }
        )
    return sorted(inventory, key=lambda workspace: (workspace["name"].lower(), workspace["id"]))


def _capacity_workload_guidance(
    workload_state: object,
    has_custom_memory: bool,
    eventhouse_available: bool,
) -> tuple[str, str]:
    state = str(workload_state or "").casefold()
    if state == "disabled":
        if has_custom_memory:
            return (
                "Deshabilitado con límite personalizado",
                "No requiere revisión de consumo mientras permanezca deshabilitado. "
                "Valide el límite personalizado antes de volver a habilitarlo.",
            )
        return (
            "Deshabilitado",
            "No requiere revisión de consumo mientras permanezca deshabilitado.",
        )

    if state == "enabled":
        consumption_source = (
            "la sección Salud de capacidad basada en Eventhouse"
            if eventhouse_available
            else "la aplicación Microsoft Fabric Capacity Metrics"
        )
        if has_custom_memory:
            return (
                "Habilitado con límite personalizado",
                "Valide que el límite personalizado esté justificado y documentado, "
                f"y contraste la configuración con el consumo observado en {consumption_source}.",
            )
        return (
            "Habilitado con configuración predeterminada",
            "No se detectó un límite de memoria personalizado. "
            f"Revise el consumo observado en {consumption_source} antes de decidir "
            "si necesita ajustar la configuración.",
        )

    return (
        "Estado no reconocido",
        "Valide el estado del workload en el portal de administración de Fabric "
        "antes de modificar su configuración.",
    )


def _eventhouse_capacity_health(
    snapshot: TenantSnapshot,
) -> tuple[dict[str, object] | None, list[dict[str, object]]]:
    source = snapshot.collection_status.get("capacity_events") or {}
    if (
        source.get("source") != "eventhouse"
        or source.get("status") not in {"success", "partial"}
    ):
        return None, []

    source_summary: dict[str, object] = {
        "status": source.get("status"),
        "status_label": (
            "Disponible" if source.get("status") == "success" else "Parcial"
        ),
        "workspace": source.get("workspace_name") or "—",
        "database": source.get("database_name") or "—",
        "tables": source.get("tables") or [],
        "lookback_days": source.get("lookback_days") or "—",
        "event_count": source.get("count", 0),
        "ignored_count": source.get("ignored_count", 0),
        "duplicate_count": source.get("duplicate_count", 0),
        "candidate_count": source.get("candidate_count", 0),
    }
    capacities: list[dict[str, object]] = []
    for capacity in snapshot.capacities:
        metrics = capacity.get("capacity_events") or {}
        if not metrics:
            continue
        trend = []
        for point in metrics.get("cu_trend", []):
            trend.append(
                {
                    "date": point.get("timePoint") or "—",
                    "interactive_pct": _rounded_number(point.get("interactivePct")),
                    "background_pct": _rounded_number(point.get("backgroundPct")),
                    "total_pct": _rounded_number(point.get("totalPct")),
                    "total_bar_width": _percentage_bar_width(point.get("totalPct")),
                    "throttled": bool(point.get("throttled")),
                    "windows": point.get("windows", 0),
                    "interactive_delay_pct": _rounded_number(
                        point.get("interactiveDelayPct")
                    ),
                    "interactive_rejection_pct": _rounded_number(
                        point.get("interactiveRejectionPct")
                    ),
                    "background_rejection_pct": _rounded_number(
                        point.get("backgroundRejectionPct")
                    ),
                    "recovery_minutes": _rounded_number(
                        point.get("estimatedRecoveryMinutes")
                    ),
                }
            )
        total_operation_cu_seconds = float(
            metrics.get("total_operation_cu_seconds") or 0
        )
        workloads = []
        for workload_name, workload in (metrics.get("workload_summary") or {}).items():
            cu_seconds = float(workload.get("cu_seconds") or 0)
            workloads.append(
                {
                    "name": workload_name,
                    "operation_count": workload.get("operation_count", 0),
                    "throttled_operation_count": workload.get(
                        "throttled_operation_count", 0
                    ),
                    "failed_operation_count": workload.get(
                        "failed_operation_count", 0
                    ),
                    "cu_seconds": round(cu_seconds, 3),
                    "cu_share_pct": (
                        round(100 * cu_seconds / total_operation_cu_seconds, 1)
                        if total_operation_cu_seconds > 0
                        else 0.0
                    ),
                }
            )
        workloads.sort(
            key=lambda workload: (
                float(workload["cu_seconds"]),
                int(workload["operation_count"]),
            ),
            reverse=True,
        )
        capacities.append(
            {
                "name": capacity.get("displayName")
                or capacity.get("name")
                or capacity.get("id", "Capacidad"),
                "sku": capacity.get("sku") or capacity.get("capacitySku") or "—",
                "summary_events": metrics.get("summary_event_count", 0),
                "state_events": metrics.get("state_event_count", 0),
                "overload_events": metrics.get("overload_event_count", 0),
                "operation_count": metrics.get("operation_count", 0),
                "throttled_operation_count": metrics.get(
                    "throttled_operation_count", 0
                ),
                "failed_operation_count": metrics.get("failed_operation_count", 0),
                "total_operation_cu_seconds": round(
                    total_operation_cu_seconds, 3
                ),
                "event_start": metrics.get("event_start") or "—",
                "event_end": metrics.get("event_end") or "—",
                "trend": trend,
                "workloads": workloads,
                "workload_count": len(workloads),
            }
        )
    return source_summary, capacities


def _rounded_number(value: object) -> float | None:
    if not isinstance(value, (int, float)):
        return None
    return round(float(value), 2)


def _percentage_bar_width(value: object) -> float:
    if not isinstance(value, (int, float)):
        return 0.0
    return round(min(max(float(value), 0.0), 100.0), 2)


TEMPLATES_DIR = Path(__file__).parent / "templates"
STYLE_CSS_PATH = TEMPLATES_DIR / "assets" / "style.css"


def _env() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html"]),
    )


def write_all_outputs(
    output_dir: Path,
    snapshot: TenantSnapshot,
    collector: FindingCollector,
    tenant_label: str,
    run_metadata: dict | None = None,
) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    env = _env()
    generated_at = dt.datetime.now(dt.timezone.utc).isoformat()
    generated_local = dt.datetime.now().astimezone()
    month_names = (
        "enero", "febrero", "marzo", "abril", "mayo", "junio",
        "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
    )
    generated_at_display = (
        f"{generated_local.day} de {month_names[generated_local.month - 1]} de "
        f"{generated_local.year}, {generated_local:%H:%M} (hora local)"
    )
    run_metadata = run_metadata or {}

    scorecard = collector.scorecard()
    _add_score_confidence(scorecard, snapshot)
    raw_health_score = int(scorecard["score"])
    counts_by_severity = collector.counts_by_severity()
    counts_by_pillar = collector.counts_by_pillar()
    all_findings = collector.to_list()
    action_plan = build_action_plan(collector.all)
    history = None
    history_dict = history.to_dict() if history else None
    action_plan_dict = action_plan.to_dict()
    collection_status = snapshot.collection_status
    optional_sources = {"capacity_metrics"}
    scored_collection_status = {
        name: details for name, details in collection_status.items()
        if name not in optional_sources
    }
    total_sources = len(scored_collection_status)
    successful_sources = sum(
        1 for details in scored_collection_status.values() if details.get("status") == "success"
    )
    coverage_percent = round(100 * successful_sources / total_sources) if total_sources else 0
    core_sources = {"capacities", "workspaces", "tenant_settings", "gateways", "activity_events"}
    score_provisional = any(
        collection_status.get(name, {}).get("status") != "success"
        for name in core_sources
    )
    health_score_available = successful_sources > 0
    health_score = raw_health_score if health_score_available else None
    if health_score_available:
        history = build_history_comparison(
            output_dir, tenant_label, all_findings, raw_health_score
        )
    incomplete_sources = {
        name: details for name, details in collection_status.items()
        if details.get("status") != "success"
    }
    stakeholder_summary = build_stakeholder_summary(
        health_score=health_score,
        counts_by_severity=counts_by_severity,
        all_findings=all_findings,
        action_plan=action_plan_dict,
        tenant_label=tenant_label,
        history=history_dict,
    )
    capacity_inventory = [
        {
            "name": cap.get("displayName") or cap.get("name") or cap.get("id", "Capacidad"),
            "id": cap.get("id", ""),
            "sku": cap.get("sku") or cap.get("capacitySku") or "—",
            "state": cap.get("state") or cap.get("status") or "Unknown",
        }
        for cap in snapshot.capacities
    ]
    capacity_workload_inventory: list[dict[str, object]] = []
    capacity_workload_summary: list[dict[str, object]] = []
    eventhouse_available = (
        collection_status.get("capacity_events", {}).get("source") == "eventhouse"
        and collection_status.get("capacity_events", {}).get("status")
        in {"success", "partial"}
    )
    for cap in snapshot.capacities:
        capacity_name = cap.get("displayName") or cap.get("name") or cap.get("id", "Capacidad")
        capacity_state = cap.get("state") or cap.get("status") or "Unknown"
        workload_status = cap.get("workloads_status", "unavailable")
        workload_values = (cap.get("workloads") or {}).get("value", [])
        enabled_count = sum(1 for workload in workload_values if workload.get("state") == "Enabled")
        disabled_count = sum(1 for workload in workload_values if workload.get("state") == "Disabled")
        custom_count = sum(
            1 for workload in workload_values
            if workload.get("maxMemoryPercentageSetByUser", 0) not in (0, None, "")
        )
        capacity_workload_summary.append(
            {
                "capacity": capacity_name,
                "capacity_state": capacity_state,
                "enabled_count": enabled_count,
                "disabled_count": disabled_count,
                "custom_count": custom_count,
                "default_count": max(0, len(workload_values) - custom_count),
                "collection_status": workload_status,
            }
        )
        if workload_values:
            for workload in workload_values:
                max_memory = workload.get("maxMemoryPercentageSetByUser", 0)
                has_custom_memory = max_memory not in (0, None, "")
                workload_state = workload.get("state", "—")
                interpretation, recommendation = _capacity_workload_guidance(
                    workload_state,
                    has_custom_memory,
                    eventhouse_available,
                )
                capacity_workload_inventory.append(
                    {
                        "capacity": capacity_name,
                        "capacity_state": capacity_state,
                        "workload": workload.get("name", "—"),
                        "workload_state": workload_state,
                        "max_memory": "Predeterminado" if max_memory in (0, None, "") else max_memory,
                        "max_memory_raw": max_memory,
                        "collection_status": workload_status,
                        "interpretation": interpretation,
                        "recommendation": recommendation,
                    }
                )
        else:
            capacity_workload_inventory.append(
                {
                    "capacity": capacity_name,
                    "capacity_state": capacity_state,
                    "workload": "—",
                    "workload_state": "No consultado",
                    "max_memory": "—",
                    "max_memory_raw": None,
                    "collection_status": workload_status,
                    "interpretation": "No evaluable",
                    "recommendation": "La capacidad no está activa; activar la capacidad antes de evaluar sus workloads.",
                }
            )
    active_capacity_count = sum(
        1 for capacity in capacity_inventory if str(capacity["state"]).lower() == "active"
    )
    capacity_metrics_status = collection_status.get("capacity_metrics", {}).get(
        "status", "not_configured"
    )
    eventhouse_source, eventhouse_capacity_health = _eventhouse_capacity_health(
        snapshot
    )
    capacity_health_summary: list[dict[str, object]] = []
    for capacity in snapshot.capacities:
        metrics = capacity.get("capacity_events") or {}
        experimental = capacity.get("capacity_metrics_experimental") or {}
        trend = [
            point for point in metrics.get("cu_trend", [])
            if isinstance(point.get("totalPct"), (int, float))
        ]
        experimental_values = [
            row["averageUtilization24hPct"]
            for row in experimental.get("rows", [])
            if isinstance(row.get("averageUtilization24hPct"), (int, float))
        ]
        capacity_health_summary.append(
            {
                "capacity": capacity.get("displayName") or capacity.get("id", "Capacidad"),
                "sku": capacity.get("sku") or capacity.get("capacitySku") or "—",
                "avg_total_pct": round(sum(point["totalPct"] for point in trend) / len(trend), 1)
                if trend else None,
                "max_total_pct": round(max(point["totalPct"] for point in trend), 1)
                if trend else None,
                "throttled_days": sum(1 for point in trend if point.get("throttled")),
                "summary_events": metrics.get("summary_event_count", 0),
                "experimental_avg_pct": (
                    round(sum(experimental_values) / len(experimental_values), 1)
                    if experimental_values else None
                ),
                "experimental_max_pct": (
                    round(max(experimental_values), 1)
                    if experimental_values else None
                ),
                "experimental_rows": len(experimental.get("rows", [])),
            }
        )
    capacity_regions = sorted({
        str(capacity.get("region")) for capacity in snapshot.capacities
        if capacity.get("region")
    })
    active_workspaces = [
        workspace
        for workspace in snapshot.workspaces
        if str(workspace.get("state", "")).casefold() != "deleted"
    ]
    shared_workspaces = [
        workspace
        for workspace in active_workspaces
        if str(workspace.get("type", "")).casefold() not in {"personal", "personalgroup"}
    ]
    domain_source_complete = (
        collection_status.get("domains", {}).get("status") == "success"
        and collection_status.get("workspaces", {}).get("status") == "success"
    )
    domain_ids = {
        str(domain.get("id")).casefold()
        for domain in snapshot.domains
        if domain.get("id")
    }
    unassigned_workspaces = [
        workspace for workspace in shared_workspaces
        if not workspace.get("domainId")
        or str(workspace.get("domainId")).casefold() not in domain_ids
    ]
    if not shared_workspaces:
        domain_status = "No aplica"
        domain_evidence = "No se encontraron workspaces compartidos."
    elif not domain_source_complete:
        domain_status = "No evaluable"
        domain_evidence = "La recolección de workspaces o dominios no fue completa."
    elif unassigned_workspaces:
        domain_status = "No cumple"
        domain_evidence = (
            f"{len(unassigned_workspaces)} de {len(shared_workspaces)} workspace(s) "
            "no tienen un dominio válido asignado: "
            + ", ".join(
                str(workspace.get("name") or workspace.get("id", "Workspace"))
                for workspace in unassigned_workspaces[:5]
            )
        )
    else:
        domain_status = "Cumple"
        domain_evidence = (
            f"Los {len(shared_workspaces)} workspace(s) compartidos tienen un dominio válido."
        )

    git_workspace_ids = {
        connection.get("workspaceId")
        for connection in snapshot.git_connections
        if connection.get("workspaceId")
    }
    git_workspace_count = len(git_workspace_ids)
    git_source_complete = (
        collection_status.get("git_connections", {}).get("status") == "success"
    )
    pipelines_source_complete = (
        collection_status.get("deployment_pipelines", {}).get("status") == "success"
    )
    workspace_names = {
        workspace.get("id"): workspace.get("name") or workspace.get("id")
        for workspace in shared_workspaces
        if workspace.get("id")
    }
    git_provider_labels = {
        "azuredevops": "Azure DevOps",
        "github": "GitHub",
        "githubenterprise": "GitHub Enterprise",
    }
    git_connection_inventory = []
    provider_counts: dict[str, int] = {}
    for connection in snapshot.git_connections:
        provider_details = connection.get("gitProviderDetails") or {}
        provider_value = (
            connection.get("gitProviderType")
            or connection.get("providerType")
            or provider_details.get("gitProviderType")
            or provider_details.get("providerType")
            or "No informado"
        )
        provider_key = str(provider_value).replace(" ", "").casefold()
        provider = git_provider_labels.get(provider_key, str(provider_value))
        provider_counts[provider] = provider_counts.get(provider, 0) + 1
        workspace_id = connection.get("workspaceId")
        git_connection_inventory.append(
            {
                "workspace": workspace_names.get(workspace_id, workspace_id or "No informado"),
                "provider": provider,
                "repository": (
                    connection.get("repositoryName")
                    or provider_details.get("repositoryName")
                    or "No informado"
                ),
                "branch": (
                    connection.get("branchName")
                    or provider_details.get("branchName")
                    or "No informado"
                ),
            }
        )
    git_connection_inventory.sort(
        key=lambda item: (item["provider"].casefold(), item["workspace"].casefold())
    )
    git_eligible_count = len(shared_workspaces)
    git_coverage_percent = (
        round(100 * git_workspace_count / git_eligible_count)
        if git_source_complete and git_eligible_count
        else None
    )
    alm_summary = {
        "git_source_complete": git_source_complete,
        "pipelines_source_complete": pipelines_source_complete,
        "eligible_workspace_count": git_eligible_count,
        "git_workspace_count": git_workspace_count if git_source_complete else None,
        "git_coverage_percent": git_coverage_percent,
        "pipeline_count": len(snapshot.deployment_pipelines) if pipelines_source_complete else None,
        "provider_counts": [
            {"provider": provider, "count": count}
            for provider, count in sorted(provider_counts.items())
        ],
        "connections": git_connection_inventory,
    }
    architecture_readiness = [
        {
            "area": "Asignación de workspaces compartidos a dominios",
            "status": domain_status,
            "evidence": domain_evidence,
            "recommendation": (
                "Asignar cada workspace compartido a un dominio existente y validar "
                "su owner."
                if domain_status == "No cumple"
                else ""
            ),
        },
        {
            "area": "Residencia y regiones aprobadas",
            "status": "No evaluable",
            "evidence": (
                "Regiones observadas: " + (", ".join(capacity_regions) if capacity_regions else "ninguna disponible")
            ),
            "recommendation": "Proporcionar la lista de regiones aprobadas y los requisitos de residencia/latencia para comparar.",
        },
        {
            "area": "Git para workspaces críticos",
            "status": "No evaluable",
            "evidence": (
                f"{git_workspace_count} workspace(s) con conexión Git; no se proporcionó inventario de workspaces críticos."
                if git_source_complete
                else "No se pudo completar la consulta de conexiones Git."
            ),
            "recommendation": "Identificar workspaces críticos y conectar a Git los que requieren control de cambios.",
        },
        {
            "area": "Deployment pipelines para contenido crítico",
            "status": "No evaluable",
            "evidence": (
                f"{len(snapshot.deployment_pipelines)} pipeline(s) detectado(s); no se proporcionó el alcance de producción esperado."
                if pipelines_source_complete
                else "No se pudo completar la consulta de deployment pipelines."
            ),
            "recommendation": "Definir contenido crítico y ambientes de promoción; crear pipelines para los flujos que lo requieran.",
        },
        {
            "area": "Disaster Recovery",
            "status": "No evaluable",
            "evidence": "La metadata recolectada no determina criticidad ni objetivos de recuperación.",
            "recommendation": "Documentar criticidad y RTO/RPO con los owners; después validar si OneLake DR satisface esos objetivos.",
        },
        {
            "area": "Fabric IQ / semántica compartida",
            "status": "No evaluable",
            "evidence": "No se definió qué dominios requieren definiciones semánticas compartidas ni su criterio de aceptación.",
            "recommendation": "Identificar métricas y entidades compartidas prioritarias y acordar cómo se publican y gobiernan.",
        },
    ]
    architecture_readiness_counts = {
        "compliant": sum(1 for item in architecture_readiness if item["status"] == "Cumple"),
        "non_compliant": sum(1 for item in architecture_readiness if item["status"] == "No cumple"),
        "not_evaluable": sum(1 for item in architecture_readiness if item["status"] == "No evaluable"),
        "not_applicable": sum(1 for item in architecture_readiness if item["status"] == "No aplica"),
    }
    deleted_workspace_inventory = _deleted_workspace_inventory(snapshot.workspaces)

    context = {
        "inline_css": STYLE_CSS_PATH.read_text(encoding="utf-8"),
        "tenant_label": tenant_label,
        "app_version": __version__,
        "generated_at": generated_at,
        "generated_at_display": generated_at_display,
        "run_metadata": run_metadata,
        "health_score": health_score,
        "scorecard": scorecard,
        "counts_by_severity": counts_by_severity,
        "counts_by_pillar": counts_by_pillar,
        "pillars": [p.value for p in Pillar],
        "findings_by_pillar": {p.value: [f.to_dict() for f in collector.by_pillar(p)] for p in Pillar},
        "all_findings": all_findings,
        "capacity_count": len(snapshot.capacities),
        "capacity_inventory": capacity_inventory,
        "capacity_workload_inventory": capacity_workload_inventory,
        "capacity_workload_summary": capacity_workload_summary,
        "capacity_workload_count": sum(
            1 for row in capacity_workload_inventory if row["workload"] != "—"
        ),
        "capacity_workload_review_count": sum(
            1 for row in capacity_workload_inventory if row["interpretation"] == "Revisar"
        ),
        "active_capacity_count": active_capacity_count,
        "inactive_capacity_count": len(capacity_inventory) - active_capacity_count,
        "capacity_metrics_status": capacity_metrics_status,
        "capacity_health_summary": capacity_health_summary,
        "eventhouse_source": eventhouse_source,
        "eventhouse_capacity_health": eventhouse_capacity_health,
        "alm_summary": alm_summary,
        "architecture_readiness": architecture_readiness,
        "architecture_readiness_counts": architecture_readiness_counts,
        "workspace_count": len(active_workspaces),
        "total_workspace_count": len(snapshot.workspaces),
        "deleted_workspace_count": len(deleted_workspace_inventory),
        "deleted_workspace_inventory": deleted_workspace_inventory,
        "capacities": snapshot.capacities,
        "action_plan": action_plan_dict,
        "history": history_dict,
        "svg_severity_donut": charts.severity_donut(counts_by_severity),
        "svg_pillar_bar": charts.pillar_bar_chart(counts_by_pillar),
        "svg_health_gauge": charts.health_score_gauge(raw_health_score if health_score_available else 0),
        "health_score_available": health_score_available,
        "stakeholder": stakeholder_summary,
        "collection_status": collection_status,
        "incomplete_sources": incomplete_sources,
        "collection_limitations": _collection_limitations(collection_status),
        "coverage_percent": coverage_percent,
        "successful_sources": successful_sources,
        "total_sources": total_sources,
        "score_provisional": score_provisional,
        "health_score_display": str(health_score) if health_score is not None else "N/D",
    }

    paths: dict[str, Path] = {}

    full_report = env.get_template("report.html.j2").render(**context)
    full_path = output_dir / "Assessment_Report.html"
    full_path.write_text(full_report, encoding="utf-8")
    paths["report"] = full_path

    exec_report = env.get_template("executive_summary.html.j2").render(**context)
    exec_path = output_dir / "Executive_Summary.html"
    exec_path.write_text(exec_report, encoding="utf-8")
    paths["executive_summary"] = exec_path

    stakeholder_report = env.get_template("stakeholder_summary.html.j2").render(**context)
    stakeholder_path = output_dir / "Stakeholder_Summary.html"
    stakeholder_path.write_text(stakeholder_report, encoding="utf-8")
    paths["stakeholder_summary"] = stakeholder_path


    json_path = output_dir / "Assessment_Data.json"
    json_path.write_text(
        json.dumps(
            {
                "tenant_label": tenant_label,
                "app_version": __version__,
                "generated_at": generated_at,
                "run_metadata": run_metadata,
                "health_score": health_score,
                "raw_health_score": raw_health_score,
                "scorecard": scorecard,
                "capacities": snapshot.capacities,
                "workspaces": snapshot.workspaces,
                "domains": snapshot.domains,
                "tenant_settings": snapshot.tenant_settings,
                "delegated_tenant_setting_overrides": snapshot.delegated_tenant_setting_overrides,
                "gateways": snapshot.gateways,
                "git_connections": snapshot.git_connections,
                "deployment_pipelines": snapshot.deployment_pipelines,
                "refreshables": snapshot.refreshables,
                "technical_assessment_enabled": snapshot.technical_assessment_enabled,
                "collection_status": snapshot.collection_status,
                "coverage_percent": coverage_percent,
                "score_provisional": score_provisional,
                "findings": collector.to_list(),
            },
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )
    paths["json"] = json_path

    diagnostics_path = output_dir / "Run_Diagnostics.json"
    diagnostics_path.write_text(
        json.dumps(
            {
                "app_version": __version__,
                "generated_at": generated_at,
                "tenant_label": tenant_label,
                "health_score": health_score,
                "score_method": scorecard["method"],
                "score_confidence_percent": scorecard["confidence_percent"],
                "coverage_percent": coverage_percent,
                "score_provisional": score_provisional,
                "run_metadata": run_metadata,
                "collection_status": snapshot.collection_status,
                "finding_counts": counts_by_severity,
                "output_files": [
                    "Assessment_Report.html",
                    "Executive_Summary.html",
                    "Stakeholder_Summary.html",
                    "Assessment_Data.json",
                    "Findings.csv",
                    "Capacity_Workloads.csv",
                    "Run_Diagnostics.json",
                ],
            },
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )
    paths["diagnostics"] = diagnostics_path

    csv_path = output_dir / "Findings.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "pillar", "severity", "control_id", "title", "detail",
                "recommendation", "resource",
            ],
        )
        writer.writeheader()
        for finding in collector.to_list():
            writer.writerow({k: finding.get(k, "") for k in writer.fieldnames})
    paths["csv"] = csv_path

    workloads_csv_path = output_dir / "Capacity_Workloads.csv"
    with workloads_csv_path.open("w", newline="", encoding="utf-8") as f:
        fieldnames = [
            "capacity",
            "capacity_state",
            "workload",
            "workload_state",
            "max_memory",
            "max_memory_raw",
            "collection_status",
            "interpretation",
            "recommendation",
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(capacity_workload_inventory)
    paths["capacity_workloads_csv"] = workloads_csv_path

    logger.info("Reports written to %s", output_dir)
    return paths
