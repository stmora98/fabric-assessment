"""Sample tenant snapshot used by `--demo` so the report/checks can be
exercised and demoed to a stakeholder without live tenant access.

The shape mirrors what `collector.py` builds from real Fabric/Power BI Admin
API responses (see TenantSnapshot in that module) — intentionally realistic
so switching from demo data to live data is a drop-in change.
"""
from __future__ import annotations

from .collector import TenantSnapshot


def build_demo_snapshot(technical_assessment: bool = False) -> TenantSnapshot:
    capacities = [
        {
            "id": "cap-001",
            "displayName": "Fabric-Prod-F64",
            "sku": "F64",
            "region": "East US",
            "state": "Active",
            "admins": ["admin1@contoso.com", "admin2@contoso.com"],
            "cu_trend": [
                {"day": i, "interactivePct": v[0], "backgroundPct": v[1], "throttled": v[2]}
                for i, v in enumerate(
                    [
                        (62, 30, False), (58, 33, False), (71, 41, False), (95, 40, True),
                        (88, 52, True), (60, 35, False), (55, 28, False), (67, 30, False),
                        (91, 44, True), (73, 39, False), (64, 31, False), (59, 29, False),
                        (77, 36, False), (92, 47, True),
                    ]
                )
            ],
            "autoscale_enabled": False,
        },
        {
            "id": "cap-002",
            "displayName": "Fabric-Dev-F8",
            "sku": "F8",
            "region": "East US",
            "state": "Active",
            "admins": ["admin1@contoso.com"],
            "cu_trend": [
                {"day": i, "interactivePct": v[0], "backgroundPct": v[1], "throttled": v[2]}
                for i, v in enumerate([(12, 5, False)] * 14)
            ],
            "autoscale_enabled": False,
        },
    ]

    workspaces = [
        {
            "id": "ws-001", "name": "Sales Analytics - PROD", "type": "Workspace",
            "state": "Active", "capacityId": "cap-001", "domainId": "dom-sales",
            "sensitivityLabel": "Confidential",
            "items": [
                {"id": "i1", "type": "Lakehouse", "name": "SalesLakehouse", "lastModified": "2026-08-20"},
                {"id": "i2", "type": "Pipeline", "name": "IngestSales", "lastModified": "2026-09-01"},
                {"id": "i3", "type": "Report", "name": "Sales Exec Dashboard", "lastModified": "2026-09-10"},
            ],
            "users": [
                {"identifier": "Sales-Admins-Group", "principalType": "Group", "groupUserAccessRight": "Admin"},
                {"identifier": "analyst1@contoso.com", "principalType": "User", "groupUserAccessRight": "Contributor"},
            ],
        },
        {
            "id": "ws-002", "name": "test123", "type": "Workspace",
            "state": "Active", "capacityId": "cap-002", "domainId": None,
            "sensitivityLabel": None,
            "items": [
                {"id": "i4", "type": "Notebook", "name": "scratch", "lastModified": "2025-11-02"},
            ],
            "users": [
                {"identifier": "dev1@contoso.com", "principalType": "User", "groupUserAccessRight": "Admin"},
                {"identifier": "dev2@contoso.com", "principalType": "User", "groupUserAccessRight": "Admin"},
                {"identifier": "dev3@contoso.com", "principalType": "User", "groupUserAccessRight": "Admin"},
            ],
        },
        {
            "id": "ws-003", "name": "Finance Reporting", "type": "Workspace",
            "state": "Active", "capacityId": "cap-001", "domainId": "dom-finance",
            "sensitivityLabel": "Highly Confidential",
            "items": [
                {"id": "i5", "type": "Warehouse", "name": "FinanceWarehouse", "lastModified": "2026-09-12"},
                {"id": "i6", "type": "Report", "name": "Board Report", "lastModified": "2026-09-14"},
            ],
            "users": [
                {"identifier": "Finance-Admins-Group", "principalType": "Group", "groupUserAccessRight": "Admin"},
            ],
        },
        {
            "id": "ws-004", "name": "Maria Gomez's workspace", "type": "PersonalGroup",
            "state": "Active", "capacityId": None, "domainId": None,
            "sensitivityLabel": None,
            "items": [
                {"id": "i7", "type": "Report", "name": "personal draft", "lastModified": "2025-02-11"},
            ],
            "users": [
                {"identifier": "maria.gomez@contoso.com", "principalType": "User", "groupUserAccessRight": "Admin"},
            ],
        },
    ]

    domains = [
        {"id": "dom-sales", "displayName": "Sales", "workspaceCount": 1},
        {"id": "dom-finance", "displayName": "Finance", "workspaceCount": 1},
    ]

    tenant_settings = [
        {"settingName": "AuditAndUsageMetrics", "title": "Log de auditoría", "enabled": True},
        {"settingName": "ExportToCsv", "title": "Exportar a CSV", "enabled": True, "enabledSecurityGroups": []},
        {"settingName": "AllowExternalSharing", "title": "Compartir con externos", "enabled": True, "enabledSecurityGroups": []},
        {"settingName": "CertificationOfPromotedContent", "title": "Certificación de contenido", "enabled": False},
        {"settingName": "PublishToWeb", "title": "Publicar en la web", "enabled": True, "enabledSecurityGroups": []},
        {"settingName": "DataLineage", "title": "Linaje de datos", "enabled": True},
    ]

    gateways = [
        {"id": "gw-001", "type": "Resource", "displayName": "OnPrem-SQL-Gateway", "status": "Online"},
    ]

    activity_events_summary = {"total_events_last_30d": 18452, "days_with_data": 30}

    # Only ws-001 (Sales Analytics - PROD) is connected to Git — ws-003
    # (Finance) and ws-002 (test123) are not, illustrating partial ALM adoption.
    git_connections = [
        {"workspaceId": "ws-001", "gitProviderType": "AzureDevOps", "organizationName": "contoso", "repositoryName": "sales-analytics"},
    ]

    # A single dev/test/prod pipeline exists, covering only the Sales domain.
    deployment_pipelines = [
        {"id": "pl-001", "displayName": "Sales Analytics Pipeline", "stages": ["Development", "Test", "Production"]},
    ]

    # Nivel 2 (technical): sample refresh-health data, only populated when
    # the demo is asked to illustrate the -Technical pass.
    refreshables: list[dict] = []
    if technical_assessment:
        refreshables = [
            {
                "id": "ds-001", "name": "Sales Analytics Model", "kind": "Dataset",
                "refreshCount": 60, "refreshFailures": 2, "averageDuration": 8 * 60 * 1000,
                "sizeInBytes": 2 * 1024 * 1024 * 1024, "staleInDays": 0,
            },
            {
                "id": "ds-002", "name": "Finance Consolidation (legacy)", "kind": "Dataset",
                "refreshCount": 30, "refreshFailures": 11, "averageDuration": 145 * 60 * 1000,
                "sizeInBytes": 12 * 1024 * 1024 * 1024, "staleInDays": 45,
            },
            {
                "id": "df-001", "name": "Customer 360 Dataflow", "kind": "Dataflow",
                "refreshCount": 90, "refreshFailures": 1, "averageDuration": 12 * 60 * 1000,
                "sizeInBytes": 512 * 1024 * 1024, "staleInDays": 0,
            },
        ]

    return TenantSnapshot(
        capacities=capacities,
        workspaces=workspaces,
        domains=domains,
        tenant_settings=tenant_settings,
        gateways=gateways,
        activity_events_summary=activity_events_summary,
        git_connections=git_connections,
        deployment_pipelines=deployment_pipelines,
        refreshables=refreshables,
        technical_assessment_enabled=technical_assessment,
        collection_status={
            "capacities": {"status": "success", "count": len(capacities)},
            "workspaces": {"status": "success", "count": len(workspaces)},
            "domains": {"status": "success", "count": len(domains)},
            "tenant_settings": {"status": "success", "count": len(tenant_settings)},
            "gateways": {"status": "success", "count": len(gateways)},
            "activity_events": {"status": "success", "count": 18452},
            "git_connections": {"status": "success", "count": len(git_connections)},
            "deployment_pipelines": {"status": "success", "count": len(deployment_pipelines)},
            **({"refreshables": {"status": "success", "count": len(refreshables)}} if technical_assessment else {}),
        },
    )
