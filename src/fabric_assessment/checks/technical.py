"""Technical health pillar (Nivel 2): dataset/dataflow refresh health.

Reads tenant-wide "refreshables" (aggregate refresh counters — never
business data) and flags refresh reliability, refresh duration, and
staleness issues. Only runs when the assessment was invoked with
`--technical` / `-Technical`, since it is a heavier, opt-in pass meant to
be scheduled during an off-peak window.
"""
from __future__ import annotations

from ..collector import TenantSnapshot
from ..findings import Finding, Pillar, Severity
from ..rules import Rules
from .access import access_recommendation


def run(snapshot: TenantSnapshot, rules: Rules) -> list[Finding]:
    findings: list[Finding] = []

    if not snapshot.technical_assessment_enabled:
        return findings

    refreshables = snapshot.refreshables
    if not refreshables:
        findings.append(
            Finding(
                pillar=Pillar.TECHNICAL, severity=Severity.INFO,
                title="No se pudo leer la salud técnica de refrescos",
                detail="La cuenta usada no tiene acceso a `admin/capacities/refreshables`, "
                "o el tenant no tiene datasets/dataflows con historial de refresco.",
                recommendation=access_recommendation(
                    snapshot.collection_status.get("refreshables", {}).get("error"),
                    "Confirmar que la cuenta tiene rol Fabric/Power BI Administrator "
                    "y volver a ejecutar con -Technical.",
                ),
            )
        )
        return findings

    high_failure: list[dict] = []
    limited_sample_failure: list[dict] = []
    slow_warning: list[dict] = []
    slow_critical: list[dict] = []
    stale: list[dict] = []
    large_items: list[dict] = []
    total_refreshes = 0
    total_failures = 0

    for item in refreshables:
        name = item.get("name") or item.get("id", "desconocido")
        refresh_count = item.get("refreshCount") or 0
        refresh_failures = item.get("refreshFailures") or 0
        total_refreshes += refresh_count
        total_failures += refresh_failures

        if refresh_count > 0:
            failure_rate = refresh_failures / refresh_count
            if failure_rate >= rules.refresh_failure_rate_high:
                target = (
                    high_failure
                    if refresh_count >= rules.min_refresh_samples_for_critical
                    else limited_sample_failure
                )
                target.append(
                    {"name": name, "failures": refresh_failures, "total": refresh_count,
                     "rate": round(failure_rate * 100, 1)}
                )

        avg_duration_min = (item.get("averageDuration") or 0) / 60000  # ms -> min
        if avg_duration_min >= rules.refresh_duration_critical_minutes:
            slow_critical.append({"name": name, "avg_minutes": round(avg_duration_min, 1)})
        elif avg_duration_min >= rules.refresh_duration_warning_minutes:
            slow_warning.append({"name": name, "avg_minutes": round(avg_duration_min, 1)})

        last_refresh = item.get("lastRefresh") or item.get("configuredBy")
        if item.get("staleInDays") is not None and item["staleInDays"] >= rules.stale_dataset_days:
            stale.append({"name": name, "stale_days": item["staleInDays"]})

        size_mb = (item.get("sizeInBytes") or item.get("size") or 0) / (1024 * 1024)
        if size_mb >= rules.large_dataset_size_mb:
            large_items.append({"name": name, "size_mb": round(size_mb, 0)})

    if high_failure:
        findings.append(
            Finding(
                pillar=Pillar.TECHNICAL, severity=Severity.CRITICAL,
                title=f"{len(high_failure)} dataset(s)/dataflow(s) con alta tasa de fallos de refresco",
                detail=f"Al menos {high_failure[0]['rate']}% de fallos en '{high_failure[0]['name']}' "
                "y otros elementos por encima del umbral configurado.",
                recommendation="Revisar credenciales de fuente, gateways, timeouts y capacidad asignada "
                "para los elementos con mayor tasa de fallo. Priorizar los de uso crítico de negocio.",
                evidence={"items": high_failure[:20], "count": len(high_failure)},
                control_id="TECH-REFRESH-RELIABILITY",
            )
        )
    if limited_sample_failure:
        findings.append(
            Finding(
                pillar=Pillar.TECHNICAL,
                severity=Severity.WARNING,
                title=f"{len(limited_sample_failure)} dataset(s)/dataflow(s) con fallos en una muestra limitada",
                detail=f"'{limited_sample_failure[0]['name']}' supera el umbral de fallos, pero solo tiene "
                f"{limited_sample_failure[0]['total']} refrescos observados; la muestra no justifica "
                "severidad crítica.",
                recommendation="Revisar el historial y confirmar al menos "
                f"{rules.min_refresh_samples_for_critical} ejecuciones antes de concluir que existe "
                "un patrón crítico.",
                evidence={
                    "items": limited_sample_failure[:20],
                    "count": len(limited_sample_failure),
                    "minimum_samples_for_critical": rules.min_refresh_samples_for_critical,
                },
                control_id="TECH-REFRESH-RELIABILITY",
            )
        )
    elif not high_failure and total_refreshes:
        findings.append(
            Finding(
                pillar=Pillar.TECHNICAL, severity=Severity.GOOD,
                title="Sin datasets/dataflows con alta tasa de fallos de refresco",
                detail="Ningún elemento evaluado supera el umbral de fallo configurado.",
            )
        )

    if slow_critical:
        findings.append(
            Finding(
                pillar=Pillar.TECHNICAL, severity=Severity.CRITICAL,
                title=f"{len(slow_critical)} dataset(s)/dataflow(s) con duración de refresco crítica",
                detail=f"'{slow_critical[0]['name']}' promedia {slow_critical[0]['avg_minutes']} minutos "
                "por refresco, cerca de límites operativos de capacidad.",
                recommendation="Evaluar particionamiento incremental, reducir el volumen de datos, "
                "mover a Direct Lake/DirectQuery donde aplique, o aumentar el SKU de capacidad.",
                evidence={"items": slow_critical[:20], "count": len(slow_critical)},
                control_id="TECH-REFRESH-DURATION",
            )
        )
    if slow_warning:
        findings.append(
            Finding(
                pillar=Pillar.TECHNICAL, severity=Severity.WARNING,
                title=f"{len(slow_warning)} dataset(s)/dataflow(s) con refrescos lentos",
                detail=f"'{slow_warning[0]['name']}' promedia {slow_warning[0]['avg_minutes']} minutos "
                "por refresco.",
                recommendation="Revisar consultas fuente, refresco incremental y volumen de datos.",
                evidence={"items": slow_warning[:20], "count": len(slow_warning)},
                control_id="TECH-REFRESH-DURATION",
            )
        )

    if stale:
        findings.append(
            Finding(
                pillar=Pillar.TECHNICAL, severity=Severity.WARNING,
                title=f"{len(stale)} dataset(s)/dataflow(s) sin refresco reciente",
                detail=f"'{stale[0]['name']}' lleva {stale[0]['stale_days']} días sin un refresco exitoso.",
                recommendation="Confirmar si el elemento sigue en uso; si es así, revisar el scheduler de "
                "refresco; si no, considerar archivarlo o eliminarlo como parte de la higiene del tenant.",
                evidence={"items": stale[:20], "count": len(stale)},
                control_id="TECH-STALE",
            )
        )

    if large_items:
        findings.append(
            Finding(
                pillar=Pillar.TECHNICAL, severity=Severity.INFO,
                title=f"{len(large_items)} dataset(s)/dataflow(s) de gran tamaño",
                detail=f"'{large_items[0]['name']}' tiene aproximadamente {large_items[0]['size_mb']:.0f} MB.",
                recommendation="Evaluar modelado (agregaciones, columnas innecesarias), Direct Lake, "
                "o particionamiento para reducir el tamaño y mejorar tiempos de refresco/consulta.",
                evidence={"items": large_items[:20], "count": len(large_items)},
            )
        )

    if total_refreshes:
        overall_rate = round(100 * total_failures / total_refreshes, 1)
        findings.append(
            Finding(
                pillar=Pillar.TECHNICAL, severity=Severity.INFO,
                title="Resumen de refrescos del tenant",
                detail=f"{total_refreshes} refrescos observados, {total_failures} fallidos "
                f"({overall_rate}% de tasa de fallo general) en {len(refreshables)} elemento(s).",
                evidence={"total_refreshes": total_refreshes, "total_failures": total_failures,
                          "items_evaluated": len(refreshables)},
            )
        )
    else:
        findings.append(
            Finding(
                pillar=Pillar.TECHNICAL,
                severity=Severity.INFO,
                title="Salud técnica evaluada sin historial de refrescos",
                detail=f"Se evaluaron {len(refreshables)} elemento(s), pero la API no reportó "
                "refrescos observados en el periodo disponible.",
                recommendation="Confirmar que los datasets/dataflows tengan refrescos configurados "
                "y que el historial esté disponible antes de tomar decisiones de sizing o confiabilidad.",
                evidence={"items_evaluated": len(refreshables), "total_refreshes": 0},
            )
        )

    return findings
