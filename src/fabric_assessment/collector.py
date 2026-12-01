"""Orchestrates real API calls into a single TenantSnapshot used by all
check modules (identical shape whether it came from live APIs or --demo)."""
from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass, field
from pathlib import Path

from .checkpoint import AssessmentCheckpoint
from .concurrent_collector import ConcurrentCollector
from .fabric_api import FabricClient

logger = logging.getLogger("fabric_assessment.collector")


@dataclass
class TenantSnapshot:
    capacities: list[dict] = field(default_factory=list)
    workspaces: list[dict] = field(default_factory=list)
    domains: list[dict] = field(default_factory=list)
    tenant_settings: list[dict] = field(default_factory=list)
    delegated_tenant_setting_overrides: list[dict] = field(default_factory=list)
    gateways: list[dict] = field(default_factory=list)
    activity_events_summary: dict = field(default_factory=dict)
    git_connections: list[dict] = field(default_factory=list)
    deployment_pipelines: list[dict] = field(default_factory=list)
    refreshables: list[dict] = field(default_factory=list)
    technical_assessment_enabled: bool = False
    collection_status: dict[str, dict] = field(default_factory=dict)


def collect_live_snapshot(
    client: FabricClient,
    checkpoint_path: Path | None = None,
    resume: bool = False,
    checkpoint_tenant_key: str = "default",
    concurrent_workers: int = 4,
    technical_assessment: bool = False,
) -> TenantSnapshot:
    """Builds a TenantSnapshot from live, read-only Fabric/Power BI Admin API calls.
    
    Collects independent sources concurrently for improved performance on large tenants.
    Workspaces and their nested data (items, users) are collected sequentially per workspace
    to maintain logical coherence and avoid resource contention.
    """
    checkpoint = AssessmentCheckpoint(checkpoint_path) if checkpoint_path else None
    checkpoint_warning_emitted = False
    if checkpoint and resume:
        snapshot, completed = checkpoint.load(checkpoint_tenant_key)
    else:
        snapshot, completed = TenantSnapshot(), set()
    collection_status = snapshot.collection_status

    def persist() -> None:
        nonlocal checkpoint, checkpoint_warning_emitted
        if checkpoint:
            try:
                checkpoint.save(checkpoint_tenant_key, snapshot, completed)
            except OSError as exc:
                if not checkpoint_warning_emitted:
                    logger.warning(
                        "Could not persist checkpoint at %s; continuing without "
                        "checkpointing for this run: %s",
                        checkpoint.path,
                        exc,
                    )
                    checkpoint_warning_emitted = True
                checkpoint = None

    def record(name: str, status: str, count: int = 0, error: str | None = None) -> None:
        entry = {"status": status, "count": count}
        if error:
            entry["error"] = error
        collection_status[name] = entry
        if status != "failed":
            completed.add(name)
        persist()

    def collect_activity_events() -> list[dict]:
        """Read the audit API one UTC day at a time.

        Power BI Admin/Get Activity Events rejects windows that cross UTC
        midnight and only permits the last 28 days.
        """
        now = dt.datetime.now(dt.timezone.utc)
        events: list[dict] = []
        for days_ago in range(28):
            day = (now - dt.timedelta(days=days_ago)).date()
            start = dt.datetime.combine(day, dt.time.min)
            end = dt.datetime.combine(day, dt.time(23, 59, 59, 999000))
            if day == now.date():
                end = now.replace(tzinfo=None)
            events.extend(
                client.get_activity_events(
                    start.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                    end.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
                )
            )
        return events

    # Concurrent collection of independent top-level sources
    collector = ConcurrentCollector(max_workers=concurrent_workers)
    
    tasks = {}
    
    if "capacities" not in completed:
        tasks["capacities"] = lambda: client.list_capacities()
    
    if "domains" not in completed:
        tasks["domains"] = lambda: client.list_domains()
    
    if "tenant_settings" not in completed:
        tasks["tenant_settings"] = lambda: client.get_tenant_settings()

    if "delegated_tenant_setting_overrides" not in completed:
        tasks["delegated_tenant_setting_overrides"] = (
            lambda: client.get_delegated_tenant_setting_overrides()
        )
    
    if "gateways" not in completed:
        tasks["gateways"] = lambda: client.list_gateways()
    
    if "git_connections" not in completed:
        tasks["git_connections"] = lambda: client.discover_git_connections()
    
    if "deployment_pipelines" not in completed:
        tasks["deployment_pipelines"] = lambda: client.list_deployment_pipelines()
    
    if "activity_events" not in completed:
        tasks["activity_events"] = collect_activity_events
    
    logger.info("Starting concurrent collection of %d independent sources...", len(tasks))
    concurrent_result = collector.collect_all(tasks, completed)
    
    # Map results back to snapshot
    for metric in concurrent_result.all_metrics:
        source_name = metric.source_name
        if metric.status == "skipped":
            logger.debug("Source %s was already completed.", source_name)
            continue
        
        if metric.status == "success":
            try:
                data = metric.data
                if source_name == "capacities":
                    snapshot.capacities = data
                elif source_name == "domains":
                    snapshot.domains = data
                elif source_name == "tenant_settings":
                    snapshot.tenant_settings = data
                elif source_name == "delegated_tenant_setting_overrides":
                    snapshot.delegated_tenant_setting_overrides = data
                elif source_name == "gateways":
                    snapshot.gateways = data
                elif source_name == "git_connections":
                    snapshot.git_connections = data
                elif source_name == "deployment_pipelines":
                    snapshot.deployment_pipelines = data
                elif source_name == "activity_events":
                    event_days = {
                        str(event.get("CreationTime", ""))[:10]
                        for event in data
                        if event.get("CreationTime")
                    }
                    snapshot.activity_events_summary = {
                        "total_events_last_28d": len(data),
                        "total_events_last_30d": len(data),
                        "days_with_data": len(event_days),
                    }
                record(source_name, "success", metric.item_count)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to collect %s: %s", source_name, exc)
                record(source_name, "failed", error=str(exc))
        else:
            record(source_name, "failed", error=metric.error)

    # Enrich top-level inventories with the metadata required by the checks.
    # These calls remain read-only and are tracked separately so a failure does
    # not make the complete capacity or gateway inventory look unavailable.
    if "capacity_workloads" not in completed:
        workload_errors: list[str] = []
        workload_count = 0
        for capacity in snapshot.capacities:
            capacity_state = str(capacity.get("state", "")).strip()
            if capacity_state.lower() != "active":
                capacity["workloads"] = {}
                capacity["workloads_status"] = "skipped"
                continue
            try:
                capacity["workloads"] = client.get_capacity_workloads(capacity["id"])
                capacity["workloads_status"] = "success"
                workload_count += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Could not list workloads for capacity %s: %s",
                    capacity.get("id"),
                    exc,
                )
                capacity["workloads"] = {}
                capacity["workloads_status"] = "failed"
                workload_errors.append(f"{capacity.get('id')}: {exc}")
        all_workloads_unauthorized = bool(workload_errors) and workload_count == 0 and all(
            "PowerBINotAuthorizedException" in error for error in workload_errors
        )
        record(
            "capacity_workloads",
            "unavailable" if all_workloads_unauthorized else (
                "success" if not workload_errors else "partial"
            ),
            workload_count,
            error="; ".join(workload_errors[:10]) if workload_errors else None,
        )

    if "gateway_datasources" not in completed:
        datasource_errors: list[str] = []
        datasource_count = 0
        for gateway in snapshot.gateways:
            try:
                gateway["datasources"] = client.list_datasources(gateway["id"])
                datasource_count += len(gateway["datasources"])
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Could not list datasources for gateway %s: %s",
                    gateway.get("id"),
                    exc,
                )
                gateway["datasources"] = []
                datasource_errors.append(f"{gateway.get('id')}: {exc}")
        record(
            "gateway_datasources",
            "success" if not datasource_errors else "partial",
            datasource_count,
            error="; ".join(datasource_errors[:10]) if datasource_errors else None,
        )
    
    capacities = snapshot.capacities
    # Workspaces with nested collection (sequential per workspace, not concurrent)
    workspaces = snapshot.workspaces
    if "workspaces" not in completed:
        logger.info("Fetching workspaces...")
        workspace_status = "success"
        workspace_errors: list[str] = []
        try:
            workspaces = client.list_workspaces()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not list workspaces: %s", exc)
            workspaces = []
            workspace_status = "failed"
            record("workspaces", workspace_status, error=str(exc))
        for ws in workspaces:
            if _supports_workspace_item_inventory(ws):
                try:
                    ws["items"] = client.list_workspace_items(ws["id"])
                except Exception as exc:  # noqa: BLE001
                    if getattr(exc, "status_code", None) == 401:
                        try:
                            ws["items"] = client.list_workspace_items_admin(ws["id"])
                            ws["items_source"] = "powerbi_admin"
                            logger.info(
                                "Used Power BI admin artifact fallback for workspace %s",
                                ws.get("id"),
                            )
                        except Exception as fallback_exc:  # noqa: BLE001
                            logger.warning(
                                "Could not list items for workspace %s through either API: %s",
                                ws.get("id"),
                                fallback_exc,
                            )
                            ws["items"] = []
                            workspace_status = "partial"
                            workspace_errors.append(
                                f"items:{ws.get('id')}: {fallback_exc}"
                            )
                    else:
                        logger.warning("Could not list items for workspace %s: %s", ws.get("id"), exc)
                        ws["items"] = []
                        workspace_status = "partial"
                        workspace_errors.append(f"items:{ws.get('id')}: {exc}")
            else:
                ws["items"] = []
                ws["items_source"] = "not_applicable"
                logger.info(
                    "Workspace item inventory is not applicable for workspace %s of type %s",
                    ws.get("id"),
                    ws.get("type"),
                )
            try:
                ws["users"] = client.get_workspace_users(ws["id"])
            except Exception as exc:  # noqa: BLE001
                ws["users"] = []
                # Personal and admin workspaces are not Power BI groups, so
                # the Power BI users endpoint correctly returns 404 for them.
                if _is_not_found(exc):
                    logger.info(
                        "Workspace users are not applicable for workspace %s",
                        ws.get("id"),
                    )
                else:
                    logger.warning("Could not list users for workspace %s: %s", ws.get("id"), exc)
                    workspace_status = "partial"
                    workspace_errors.append(f"users:{ws.get('id')}: {exc}")
        fallback_count = _count_active_admin_fallbacks(workspaces)
        if fallback_count and workspace_status == "success":
            workspace_status = "partial"
            workspace_errors.append(
                f"{fallback_count} workspace(s) evaluado(s) mediante Power BI Admin API"
            )
        snapshot.workspaces = workspaces
        if workspace_status != "failed":
            record(
                "workspaces",
                workspace_status,
                len(workspaces),
                error="; ".join(workspace_errors[:10]) if workspace_errors else None,
            )
    else:
        logger.info("Skipping workspaces (restored from checkpoint).")

    for capacity in capacities:
        capacity.setdefault("cu_trend", [])

    # ---- Technical health (Nivel 2) ----------------------------------------------------
    # Opt-in second pass: aggregate refresh health (counts, failures, average/
    # median duration, size, last refresh) for every dataset/dataflow visible
    # to the admin. Metadata/statistics only — never business data. Runs with
    # whatever pacing was configured on `client` (see --request-pacing-ms),
    # so it can be scheduled for an off-peak window without affecting
    # production Fabric/Power BI capacity.
    snapshot.technical_assessment_enabled = technical_assessment
    if technical_assessment:
        if "refreshables" not in completed:
            logger.info("Fetching technical refresh health (Nivel 2, may take longer)...")
            try:
                snapshot.refreshables = client.list_refreshables()
                record("refreshables", "success", len(snapshot.refreshables))
            except Exception as exc:  # noqa: BLE001
                logger.warning("Could not list refreshables: %s", exc)
                snapshot.refreshables = []
                record("refreshables", "failed", error=str(exc))
        else:
            logger.info("Skipping refreshables (restored from checkpoint).")

    persist()
    logger.info(
        "Concurrent collection completed in %.2fs (completed: %d, failed: %d, skipped: %d)",
        concurrent_result.total_duration_seconds,
        concurrent_result.completed_count,
        concurrent_result.failed_count,
        concurrent_result.skipped_count,
    )
    return snapshot


def _is_not_found(exc: Exception) -> bool:
    return getattr(exc, "status_code", None) == 404 or "HTTP 404" in str(exc)


def _count_active_admin_fallbacks(workspaces: list[dict]) -> int:
    return sum(
        1
        for workspace in workspaces
        if workspace.get("items_source") == "powerbi_admin"
        and str(workspace.get("state", "")).lower() != "deleted"
    )


def _supports_workspace_item_inventory(workspace: dict) -> bool:
    return str(workspace.get("type", "")).casefold() != "adminworkspace"
