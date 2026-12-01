"""Workspaces pillar: naming, domains, personal/orphaned workspaces, item
sprawl, and role hygiene at the workspace level."""
from __future__ import annotations

import datetime as dt

from ..collector import TenantSnapshot
from ..findings import Finding, Pillar, Severity
from ..rules import Rules
from .access import access_recommendation


def _parse_date(value: str | None) -> dt.date | None:
    if not value:
        return None
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "")).date()
    except ValueError:
        return None


def run(snapshot: TenantSnapshot, rules: Rules) -> list[Finding]:
    findings: list[Finding] = []
    deleted_workspaces = [
        workspace
        for workspace in snapshot.workspaces
        if str(workspace.get("state", "")).lower() == "deleted"
    ]
    workspaces = [
        workspace
        for workspace in snapshot.workspaces
        if str(workspace.get("state", "")).lower() != "deleted"
    ]
    today = dt.date.today()

    if snapshot.collection_status.get("workspaces", {}).get("status") == "failed":
        error = snapshot.collection_status["workspaces"].get("error", "Error desconocido")
        findings.append(
            Finding(
                pillar=Pillar.WORKSPACES,
                severity=Severity.INFO,
                title="Workspaces no evaluados por error de API",
                detail=f"No se puede concluir que el tenant esté vacío: la consulta falló ({error}).",
                recommendation=access_recommendation(
                    error,
                    "Validar el token/audience de Fabric API y el rol administrativo asignado.",
                ),
            )
        )
        return findings

    if deleted_workspaces:
        findings.append(
            Finding(
                pillar=Pillar.WORKSPACES,
                severity=Severity.INFO,
                title=f"{len(deleted_workspaces)} workspace(s) eliminado(s) aún visible(s)",
                detail=(
                    "La Admin API conserva metadata de workspaces eliminados. Se reportan por "
                    "separado y no se incluyen en los controles operativos de workspaces activos."
                ),
                recommendation=(
                    "Validar si deben restaurarse dentro del período de retención o dejar que "
                    "finalice su eliminación; actualizar integraciones que aún usen sus IDs."
                ),
                evidence={
                    "count": len(deleted_workspaces),
                    "workspaces": [
                        {
                            "id": workspace.get("id"),
                            "name": workspace.get("name"),
                            "capacityId": workspace.get("capacityId"),
                            "itemCount": len(workspace.get("items", [])),
                        }
                        for workspace in deleted_workspaces
                    ],
                },
            )
        )

    if not workspaces:
        findings.append(
            Finding(
                pillar=Pillar.WORKSPACES, severity=Severity.INFO,
                title="No se encontraron workspaces activos",
                detail="La cuenta usada para el assessment no ve ningún workspace activo, o el tenant está vacío.",
            )
        )
        return findings

    personal = [w for w in workspaces if w.get("type") == "PersonalGroup"]
    dedicated = [w for w in workspaces if w.get("capacityId")]
    no_domain = [w for w in workspaces if w.get("type") == "Workspace" and not w.get("domainId")]
    admin_fallback = [w for w in workspaces if w.get("items_source") == "powerbi_admin"]

    if admin_fallback:
        findings.append(
            Finding(
                pillar=Pillar.WORKSPACES,
                severity=Severity.INFO,
                title="Cobertura parcial de items Fabric por workspace",
                detail=(
                    f"{len(admin_fallback)} workspace(s) se evaluaron mediante la Admin API de Power BI. "
                    "Esta ruta cubre artefactos Power BI, pero puede omitir tipos nativos de Fabric."
                ),
                recommendation=(
                    "Interpretar la adopción de items Fabric como parcial; para inventario nativo completo, "
                    "habilitar acceso Viewer controlado en los workspaces afectados."
                ),
                evidence={
                    "workspace_count": len(admin_fallback),
                    "workspaces": [w.get("name") for w in admin_fallback[:20]],
                    "items_source": "powerbi_admin",
                },
            )
        )

    bad_name = [
        w for w in workspaces
        if any(p in (w.get("name") or "").lower() for p in rules.workspace_name_bad_patterns)
    ]
    for w in bad_name:
        findings.append(
            Finding(
                pillar=Pillar.WORKSPACES, severity=Severity.INFO,
                title="Nombre de workspace sugiere contenido temporal/de prueba",
                detail=f"El workspace '{w.get('name')}' coincide con un patrón de nombre temporal.",
                recommendation="Definir y aplicar una convención de nombres estándar "
                "(ej. `<Dominio>-<Área>-<Ambiente>`) y archivar/eliminar workspaces de prueba.",
                resource=w.get("name"),
            )
        )

    if personal:
        findings.append(
            Finding(
                pillar=Pillar.WORKSPACES, severity=Severity.INFO,
                title=f"{len(personal)} workspace(s) personal(es) en uso",
                detail="Los workspaces personales ('My workspace') no tienen gobierno de roles ni "
                "asignación de capacidad explícita, y su contenido se pierde si el usuario sale del tenant.",
                recommendation="Migrar contenido relevante de negocio desde workspaces personales hacia "
                "workspaces compartidos con roles y capacidad asignados explícitamente.",
                evidence={"count": len(personal), "workspaces": [w.get("name") for w in personal]},
            )
        )

    if no_domain:
        findings.append(
            Finding(
                pillar=Pillar.WORKSPACES, severity=Severity.INFO,
                title=f"{len(no_domain)} workspace(s) sin dominio asignado",
                detail="Los dominios de Fabric permiten aplicar políticas y ownership por área de negocio; "
                "estos workspaces no pertenecen a ninguno.",
                recommendation="Asignar cada workspace a un dominio (Sales, Finance, etc.) para habilitar "
                "gobierno y reporting por área.",
                evidence={"count": len(no_domain)},
            )
        )

    if not dedicated:
        findings.append(
            Finding(
                pillar=Pillar.WORKSPACES, severity=Severity.WARNING,
                title="Ningún workspace corre en capacidad Fabric dedicada",
                detail="Todos los workspaces visibles usan capacidad compartida/Pro o no tienen capacidad asignada.",
                recommendation="Confirmar el plan de migración de workspaces críticos hacia capacidad Fabric.",
                control_id="WS-CAPACITY",
            )
        )

    item_type_totals: dict[str, int] = {}
    for w in workspaces:
        for item in w.get("items", []):
            item_type_totals[item.get("type", "Unknown")] = item_type_totals.get(item.get("type", "Unknown"), 0) + 1

        # admin hygiene at workspace-level
        admins = [u for u in w.get("users", []) if u.get("groupUserAccessRight") == "Admin"]
        individual_admins = [a for a in admins if a.get("principalType") == "User"]
        if len(admins) > rules.max_admins_per_workspace:
            findings.append(
                Finding(
                    pillar=Pillar.WORKSPACES, severity=Severity.WARNING,
                    title="Workspace con demasiados administradores",
                    detail=f"'{w.get('name')}' tiene {len(admins)} admins (umbral recomendado: "
                    f"{rules.max_admins_per_workspace}).",
                    recommendation="Revisar la lista de admins y reducir a las personas/grupos "
                    "estrictamente necesarios; usar grupos de Entra ID en vez de usuarios individuales.",
                    resource=w.get("name"),
                    control_id="WS-ADMIN-COUNT",
                )
            )
        if admins and individual_admins and len(individual_admins) == len(admins):
            findings.append(
                Finding(
                    pillar=Pillar.WORKSPACES, severity=Severity.INFO,
                    title="Todos los admins del workspace son usuarios individuales",
                    detail=f"'{w.get('name')}' no usa ningún grupo de seguridad para administración.",
                    recommendation="Reemplazar asignaciones individuales por un grupo de Entra ID para "
                    "facilitar altas/bajas de personal sin tocar el workspace.",
                    resource=w.get("name"),
                )
            )

        # inactivity check based on most-recently-modified item
        last_dates = [_parse_date(i.get("lastModified")) for i in w.get("items", [])]
        last_dates = [d for d in last_dates if d]
        if last_dates:
            most_recent = max(last_dates)
            age_days = (today - most_recent).days
            if age_days >= rules.workspace_inactive_days:
                findings.append(
                    Finding(
                        pillar=Pillar.WORKSPACES, severity=Severity.INFO,
                        title="Workspace posiblemente inactivo",
                        detail=f"'{w.get('name')}' no muestra cambios en sus items desde hace {age_days} días.",
                        recommendation="Confirmar con el owner si sigue en uso; si no, archivar o eliminar "
                        "para reducir sprawl y liberar CU/almacenamiento.",
                        resource=w.get("name"),
                        evidence={"inactive_days": age_days},
                    )
                )

    if item_type_totals:
        findings.append(
            Finding(
                pillar=Pillar.WORKSPACES, severity=Severity.GOOD,
                title="Inventario de tipos de item en el tenant",
                detail="Distribución de items por tipo across todos los workspaces evaluados.",
                evidence=item_type_totals,
            )
        )

        total_items = sum(item_type_totals.values())
        native_items = sum(
            count for item_type, count in item_type_totals.items()
            if item_type in rules.fabric_native_item_types
        )
        native_share = round(100 * native_items / total_items) if total_items else 0
        if native_items == 0:
            findings.append(
                Finding(
                    pillar=Pillar.WORKSPACES, severity=Severity.INFO,
                    title="Sin adopción de motores nativos de Fabric (solo Power BI clásico)",
                    detail="Todos los items detectados son reports/datasets/dashboards/dataflows; no se "
                    "encontraron Lakehouses, Warehouses, Notebooks, Pipelines, Eventstreams u otros "
                    "elementos que usen OneLake como almacenamiento común.",
                    recommendation="Evaluar casos de uso candidatos a Lakehouse/Warehouse (ingesta, ETL, "
                    "ciencia de datos) para aprovechar OneLake y capacidades unificadas de Fabric más allá "
                    "de BI clásico.",
                    evidence={"native_items": native_items, "total_items": total_items},
                )
            )
        else:
            findings.append(
                Finding(
                    pillar=Pillar.WORKSPACES, severity=Severity.GOOD,
                    title="Adopción de motores nativos de Fabric en curso",
                    detail=f"{native_items} de {total_items} items ({native_share}%) usan engines nativos "
                    "de Fabric (Lakehouse/Warehouse/Notebook/Pipeline/Eventstream/etc.) sobre OneLake.",
                    evidence={"native_items": native_items, "total_items": total_items, "native_share_pct": native_share},
                )
            )

    return findings
