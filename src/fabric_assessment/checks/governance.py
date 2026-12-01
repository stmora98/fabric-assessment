"""Governance pillar: tenant settings, endorsement/certification, lineage,
audit logging, and lifecycle hygiene."""
from __future__ import annotations

from ..collector import TenantSnapshot
from ..findings import Finding, Pillar, Severity
from ..rules import Rules
from .access import access_recommendation


def _setting(snapshot: TenantSnapshot, name: str) -> dict | None:
    return next((s for s in snapshot.tenant_settings if s.get("settingName") == name), None)


def run(snapshot: TenantSnapshot, rules: Rules) -> list[Finding]:
    findings: list[Finding] = []

    if snapshot.collection_status.get("tenant_settings", {}).get("status") == "failed":
        error = snapshot.collection_status["tenant_settings"].get("error", "Error desconocido")
        findings.append(
            Finding(
                pillar=Pillar.GOVERNANCE,
                severity=Severity.INFO,
                title="Tenant settings no evaluados por error de API",
                detail=f"No se puede concluir que no existan controles: la consulta falló ({error}).",
                recommendation=access_recommendation(
                    error,
                    "Validar que la cuenta tenga rol Fabric Administrator o Power BI Administrator, consentimiento Fabric Tenant.Read.All y que la ruta de la Admin API esté disponible.",
                ),
            )
        )
    elif not snapshot.tenant_settings:
        findings.append(
            Finding(
                pillar=Pillar.GOVERNANCE, severity=Severity.INFO,
                title="No se pudieron leer los tenant settings",
                detail="La cuenta usada no tiene acceso a `admin/tenantsettings`, o el tenant no expuso ninguno.",
                recommendation="Confirmar que la cuenta tiene rol Fabric/Power BI Administrator.",
            )
        )
    else:
        missing_required_settings = [
            setting_name
            for setting_name in rules.required_tenant_settings_enabled
            if _setting(snapshot, setting_name) is None
        ]
        if missing_required_settings:
            findings.append(
                Finding(
                    pillar=Pillar.GOVERNANCE,
                    severity=Severity.INFO,
                    title="Controles de gobierno no pudieron evaluarse completamente",
                    detail=(
                        "La Admin API no devolvió estos tenant settings: "
                        + ", ".join(missing_required_settings)
                        + "."
                    ),
                    recommendation=(
                        "Confirmar la cobertura de la ruta de Admin API y validar estos controles "
                        "manualmente antes de concluir que están deshabilitados."
                    ),
                    evidence={"missing_settings": missing_required_settings},
                )
            )

        for setting_name in rules.required_tenant_settings_enabled:
            setting = _setting(snapshot, setting_name)
            if setting is None:
                continue
            if not setting.get("enabled"):
                findings.append(
                    Finding(
                        pillar=Pillar.GOVERNANCE, severity=Severity.WARNING,
                        title=f"'{setting.get('title', setting_name)}' está deshabilitado",
                        detail=f"El tenant setting '{setting_name}' está apagado.",
                        recommendation="Habilitar este control — es una base recomendada de gobierno para "
                        "cualquier tenant de Fabric en producción.",
                        control_id="GOV-BASELINE",
                    )
                )
            else:
                findings.append(
                    Finding(
                        pillar=Pillar.GOVERNANCE, severity=Severity.GOOD,
                        title=f"'{setting.get('title', setting_name)}' habilitado",
                        detail=f"El tenant setting '{setting_name}' está activo.",
                    )
                )

        for setting_name in rules.watch_tenant_settings_open:
            setting = _setting(snapshot, setting_name)
            if setting and setting.get("enabled") and not setting.get("enabledSecurityGroups"):
                findings.append(
                    Finding(
                        pillar=Pillar.GOVERNANCE, severity=Severity.INFO,
                        title=f"'{setting.get('title', setting_name)}' habilitado para todo el tenant",
                        detail=f"'{setting_name}' está encendido sin restricción a grupos de seguridad "
                        "específicos.",
                        recommendation="Evaluar acotar esta capacidad a los grupos que realmente la necesitan.",
                    )
                )

        certification = _setting(snapshot, "CertificationOfPromotedContent")
        if certification is not None and not certification.get("enabled"):
            findings.append(
                Finding(
                    pillar=Pillar.GOVERNANCE, severity=Severity.INFO,
                    title="Certificación de contenido no habilitada",
                    detail="Sin certificación/endorsement, los usuarios no tienen forma de distinguir "
                    "contenido confiable/gobernado del experimental.",
                    recommendation="Habilitar 'Endorsement' y definir un proceso de certificación para "
                    "datasets/reports críticos de negocio.",
                )
            )

    domains = snapshot.domains
    workspaces_without_domain = sum(
        1 for w in snapshot.workspaces if w.get("type") == "Workspace" and not w.get("domainId")
    )
    if not domains and snapshot.workspaces:
        findings.append(
            Finding(
                pillar=Pillar.GOVERNANCE, severity=Severity.INFO,
                title="No hay dominios de Fabric configurados",
                detail="Los dominios permiten aplicar políticas de gobierno (retención, certificación, "
                "acceso) por área de negocio.",
                recommendation="Definir una estructura de dominios (ej. por unidad de negocio) y asignar "
                "workspaces existentes.",
            )
        )

    activity = snapshot.activity_events_summary
    event_count = activity.get("total_events_last_28d", activity.get("total_events_last_30d", 0))
    if activity and event_count == 0:
        findings.append(
            Finding(
                pillar=Pillar.GOVERNANCE, severity=Severity.WARNING,
                title="El log de auditoría no muestra eventos recientes",
                detail="No se registraron eventos de actividad en los últimos 28 días.",
                recommendation="Confirmar que 'Audit and usage metrics' está habilitado y que hay actividad "
                "real en el tenant; sin esto no hay trazabilidad para investigaciones de seguridad.",
                control_id="GOV-AUDIT",
            )
        )
    elif activity:
        findings.append(
            Finding(
                pillar=Pillar.GOVERNANCE, severity=Severity.GOOD,
                title="Log de auditoría activo y con datos",
                detail=f"{event_count} eventos registrados en {activity.get('days_with_data')} día(s) "
                "de los últimos 28 días.",
            )
        )

    # ---- ALM / lifecycle maturity: Git integration ----------------------------------------------------
    real_workspaces = [w for w in snapshot.workspaces if w.get("type") == "Workspace"]
    git_source_complete = (
        snapshot.collection_status.get("git_connections", {}).get("status") == "success"
    )
    if real_workspaces and git_source_complete:
        git_connected_ids = {c.get("workspaceId") for c in snapshot.git_connections}
        git_connected_count = sum(1 for w in real_workspaces if w.get("id") in git_connected_ids)
        git_ratio = git_connected_count / len(real_workspaces)
        if git_ratio < rules.min_git_connected_workspace_ratio:
            findings.append(
                Finding(
                    pillar=Pillar.GOVERNANCE, severity=Severity.INFO,
                    title="Baja adopción de integración con Git",
                    detail=f"Solo {git_connected_count} de {len(real_workspaces)} workspace(s) "
                    f"({round(100 * git_ratio)}%) están conectados a un repositorio Git (Azure DevOps/GitHub).",
                    recommendation="Conectar workspaces con contenido crítico de negocio a Git para control "
                    "de versiones, revisión de cambios (PRs) y despliegue reproducible.",
                    evidence={"git_connected": git_connected_count, "total_workspaces": len(real_workspaces)},
                    control_id="GOV-GIT",
                )
            )
        else:
            findings.append(
                Finding(
                    pillar=Pillar.GOVERNANCE, severity=Severity.GOOD,
                    title="Buena adopción de integración con Git",
                    detail=f"{git_connected_count} de {len(real_workspaces)} workspace(s) "
                    f"({round(100 * git_ratio)}%) están conectados a un repositorio Git.",
                    evidence={"git_connected": git_connected_count, "total_workspaces": len(real_workspaces)},
                    control_id="GOV-GIT",
                )
            )

    # ---- ALM / lifecycle maturity: Deployment Pipelines ----------------------------------------------------
    pipelines_source_complete = (
        snapshot.collection_status.get("deployment_pipelines", {}).get("status") == "success"
    )
    if real_workspaces and pipelines_source_complete:
        pipeline_count = len(snapshot.deployment_pipelines)
        if pipeline_count < rules.min_expected_deployment_pipelines:
            findings.append(
                Finding(
                    pillar=Pillar.GOVERNANCE, severity=Severity.INFO,
                    title="Sin deployment pipelines configurados",
                    detail="No se detectó ningún deployment pipeline (promoción dev → test → prod) "
                    "en el tenant.",
                    recommendation="Definir al menos un deployment pipeline para el contenido crítico, "
                    "de forma que los cambios pasen por un ciclo de desarrollo/prueba antes de producción.",
                    control_id="GOV-PIPELINES",
                )
            )
        else:
            findings.append(
                Finding(
                    pillar=Pillar.GOVERNANCE, severity=Severity.GOOD,
                    title="Deployment pipelines en uso",
                    detail=f"Se detectaron {pipeline_count} deployment pipeline(s) configurados para "
                    "promoción entre ambientes.",
                    evidence={"pipeline_count": pipeline_count},
                    control_id="GOV-PIPELINES",
                )
            )

    return findings
