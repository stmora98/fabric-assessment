"""Connectivity pillar: on-premises/VNet gateways, data source hygiene, and
OneLake shortcut/mirroring visibility (best-effort — depends on what the
Admin API surfaces for the signed-in account)."""
from __future__ import annotations

from ..collector import TenantSnapshot
from ..findings import Finding, Pillar, Severity
from ..rules import Rules
from .access import access_recommendation


def run(snapshot: TenantSnapshot, rules: Rules) -> list[Finding]:
    findings: list[Finding] = []
    gateways = snapshot.gateways

    if snapshot.collection_status.get("gateways", {}).get("status") == "failed":
        error = snapshot.collection_status["gateways"].get("error", "Error desconocido")
        findings.append(
            Finding(
                pillar=Pillar.CONNECTIVITY,
                severity=Severity.INFO,
                title="Gateways no evaluados por error de API",
                detail=f"No se puede concluir que no existan gateways: la consulta falló ({error}).",
                recommendation=access_recommendation(
                    error,
                    "Validar permisos de administración de Power BI y el token usado para la Admin API.",
                ),
            )
        )
        return findings

    if not gateways:
        findings.append(
            Finding(
                pillar=Pillar.CONNECTIVITY, severity=Severity.INFO,
                title="No se detectaron gateways registrados",
                detail="No hay gateways on-premises o de VNet visibles para esta cuenta.",
                recommendation="Si el cliente tiene fuentes on-premises, confirmar si usan un gateway "
                "no visible para esta cuenta o si aún no han configurado conectividad híbrida.",
            )
        )
        return findings

    offline = [g for g in gateways if g.get("status") not in ("Online", None)]
    if offline:
        findings.append(
            Finding(
                pillar=Pillar.CONNECTIVITY, severity=Severity.WARNING,
                title=f"{len(offline)} gateway(s) no están 'Online'",
                detail="Gateways en estado distinto a Online pueden causar fallos silenciosos en "
                "refreshes programados.",
                recommendation="Revisar el servicio de gateway en el host on-premises/VM y su conectividad "
                "de red de salida.",
                evidence={"gateways": [g.get("displayName") for g in offline]},
                control_id="CON-GATEWAY-HEALTH",
            )
        )

    single_gateway = len(gateways) == 1
    if single_gateway:
        findings.append(
            Finding(
                pillar=Pillar.CONNECTIVITY, severity=Severity.INFO,
                title="Un solo gateway registrado para todo el tenant",
                detail=f"'{gateways[0].get('displayName')}' es el único gateway visible.",
                recommendation="Si hay dependencias críticas de negocio sobre este gateway, evaluar un "
                "clúster de gateway (múltiples miembros) para alta disponibilidad.",
            )
        )
    else:
        findings.append(
            Finding(
                pillar=Pillar.CONNECTIVITY, severity=Severity.GOOD,
                title="Múltiples gateways registrados",
                detail=f"Se detectaron {len(gateways)} gateways, lo que sugiere redundancia o segmentación "
                "por entorno.",
            )
        )

    return findings
