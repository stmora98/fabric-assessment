"""Security pillar: admin role hygiene, service principals, sensitivity
labels, external sharing, and workspace-level data protection posture."""
from __future__ import annotations

from ..collector import TenantSnapshot
from ..findings import Finding, Pillar, Severity
from ..rules import Rules


def _setting(snapshot: TenantSnapshot, name: str) -> dict | None:
    return next((s for s in snapshot.tenant_settings if s.get("settingName") == name), None)


def run(snapshot: TenantSnapshot, rules: Rules) -> list[Finding]:
    findings: list[Finding] = []
    active_workspaces = [
        workspace
        for workspace in snapshot.workspaces
        if str(workspace.get("state", "")).lower() != "deleted"
    ]

    total_admins = 0
    individual_admins = 0
    service_principal_admins = 0
    unlabeled_workspaces = []

    for w in active_workspaces:
        admins = [u for u in w.get("users", []) if u.get("groupUserAccessRight") == "Admin"]
        total_admins += len(admins)
        individual_admins += sum(1 for a in admins if a.get("principalType") == "User")
        service_principal_admins += sum(1 for a in admins if a.get("principalType") == "App")

        if w.get("type") == "Workspace" and not w.get("sensitivityLabel"):
            unlabeled_workspaces.append(w.get("name"))

    if total_admins:
        ratio = individual_admins / total_admins
        if ratio >= rules.max_individual_admins_ratio:
            findings.append(
                Finding(
                    pillar=Pillar.SECURITY, severity=Severity.WARNING,
                    title="Alta proporción de administradores como usuarios individuales",
                    detail=f"{individual_admins} de {total_admins} asignaciones de admin en workspaces "
                    f"({ratio*100:.0f}%) son usuarios individuales, no grupos de Entra ID.",
                    recommendation="Migrar la administración de workspaces hacia grupos de seguridad "
                    "de Entra ID; reduce el riesgo de accesos huérfanos y facilita auditoría.",
                    evidence={"individual_admins": individual_admins, "total_admins": total_admins},
                    control_id="SEC-ADMIN-MODEL",
                )
            )
        else:
            findings.append(
                Finding(
                    pillar=Pillar.SECURITY, severity=Severity.GOOD,
                    title="Buen uso de grupos para administración de workspaces",
                    detail=f"Solo {ratio*100:.0f}% de las asignaciones de admin son usuarios individuales.",
                )
            )

    if service_principal_admins:
        findings.append(
            Finding(
                pillar=Pillar.SECURITY, severity=Severity.INFO,
                title="Service principals con rol de administrador en workspaces",
                detail=f"{service_principal_admins} asignaciones de admin corresponden a service principals.",
                recommendation="Confirmar que cada service principal admin tiene un propósito documentado "
                "(ej. automatización de despliegues) y rotación de credenciales vigente.",
            )
        )

    if unlabeled_workspaces:
        findings.append(
            Finding(
                pillar=Pillar.SECURITY, severity=Severity.WARNING,
                title=f"{len(unlabeled_workspaces)} workspace(s) sin sensitivity label",
                detail="Estos workspaces no tienen una etiqueta de sensibilidad de Microsoft Purview aplicada.",
                recommendation="Aplicar sensitivity labels obligatorias por política de tenant, especialmente "
                "en workspaces con datos financieros/PII.",
                evidence={"workspaces": unlabeled_workspaces[:20], "count": len(unlabeled_workspaces)},
                control_id="SEC-LABELING",
            )
        )
    elif active_workspaces:
        findings.append(
            Finding(
                pillar=Pillar.SECURITY, severity=Severity.GOOD,
                title="Todos los workspaces evaluados tienen sensitivity label",
                detail="No se encontraron workspaces sin etiqueta de sensibilidad.",
            )
        )

    external_sharing = _setting(snapshot, "AllowExternalSharing")
    if external_sharing and external_sharing.get("enabled"):
        scoped = bool(external_sharing.get("enabledSecurityGroups"))
        findings.append(
            Finding(
                pillar=Pillar.SECURITY,
                severity=Severity.INFO if scoped else Severity.WARNING,
                title="Compartir con usuarios externos está habilitado",
                detail="El tenant permite compartir contenido con usuarios externos"
                + (" para grupos de seguridad específicos." if scoped else " para todos los usuarios."),
                recommendation="Si no está ya así, limitar esta opción a grupos de seguridad específicos "
                "en vez de dejarla abierta para todo el tenant.",
                control_id="SEC-EXTERNAL",
            )
        )

    return findings
