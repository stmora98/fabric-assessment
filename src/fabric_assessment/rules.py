"""Default, overridable thresholds used across check modules.

Roadmap item: load these from a customer-specific `rules.yaml` (see README).
For now they are sane Microsoft-recommended defaults, centralized here so
every check module reads from one place.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Rules:
    # Capacity
    cu_sustained_high_pct: int = 90          # sustained interactive CU% considered "high"
    cu_sustained_high_days: int = 3          # number of days at/above threshold to flag
    cu_underutilized_pct: int = 20           # sustained CU% considered "underutilized"
    background_share_high_pct: int = 45      # % of CU from background ops considered high (candidate for smoothing/scheduling review)

    # Workspaces
    max_admins_per_workspace: int = 5
    workspace_name_bad_patterns: tuple[str, ...] = ("test", "tmp", "temp", "prueba", "delete", "borrar", "sandbox-old")
    item_inactive_days: int = 180
    workspace_inactive_days: int = 180

    # Security
    max_individual_admins_ratio: float = 0.5  # >50% of admins as individual users (vs AAD group) flags a finding

    # Governance
    required_tenant_settings_enabled: tuple[str, ...] = (
        "AuditAndUsageMetrics",
        "DataLineage",
    )
    watch_tenant_settings_open: tuple[str, ...] = (
        "AllowExternalSharing",
        "PublishToWeb",
        "ExportToCsv",
    )
    # Item types that indicate adoption of Fabric-native engines beyond
    # classic Power BI (reports/datasets/dashboards/dataflows).
    fabric_native_item_types: tuple[str, ...] = (
        "Lakehouse", "Warehouse", "KQLDatabase", "Eventhouse", "Eventstream",
        "DataPipeline", "Pipeline", "Notebook", "SparkJobDefinition",
        "MLModel", "MLExperiment", "GraphQLApi", "MirroredDatabase",
        "MirroredWarehouse", "VariableLibrary",
    )
    # Minimum share of workspaces with an active Git connection before we
    # stop flagging "low ALM/source-control adoption".
    min_git_connected_workspace_ratio: float = 0.2
    # Minimum number of deployment pipelines before we stop flagging "no
    # dev/test/prod promotion process in place" for a tenant this size.
    min_expected_deployment_pipelines: int = 1

    # Technical health (Nivel 2 — dataset/dataflow refreshables)
    refresh_failure_rate_high: float = 0.15   # >15% of refreshes failing over the observed window
    min_refresh_samples_for_critical: int = 5 # avoid critical severity from a very small sample
    refresh_duration_warning_minutes: int = 60   # average refresh duration considered slow
    refresh_duration_critical_minutes: int = 180  # average refresh duration considered critical (near capacity limits)
    stale_dataset_days: int = 30              # no successful refresh in this many days
    large_dataset_size_mb: int = 10240        # ~10 GB, flagged for review (Import mode sizing/DirectLake candidate)


DEFAULT_RULES = Rules()
