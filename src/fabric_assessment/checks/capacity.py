"""Capacity pillar: SKU sizing, CU% (interactive vs background), throttling,
autoscale/smoothing, and sizing recommendations."""
from __future__ import annotations

from ..collector import TenantSnapshot
from ..findings import Finding, Pillar, Severity
from ..rules import Rules
from .access import access_recommendation


def run(snapshot: TenantSnapshot, rules: Rules) -> list[Finding]:
    findings: list[Finding] = []

    if snapshot.collection_status.get("capacities", {}).get("status") == "failed":
        error = snapshot.collection_status["capacities"].get("error", "Error desconocido")
        findings.append(
            Finding(
                pillar=Pillar.CAPACITY,
                severity=Severity.INFO,
                title="Capacidades no evaluadas por error de API",
                detail=f"No se puede concluir que el tenant carezca de capacidades: la consulta falló ({error}).",
                recommendation=access_recommendation(
                    error,
                    "Validar el token/audience de Fabric API y el rol Fabric Administrator o Power BI Administrator.",
                ),
            )
        )
        return findings

    if not snapshot.capacities:
        findings.append(
            Finding(
                pillar=Pillar.CAPACITY,
                severity=Severity.INFO,
                title="No se detectaron capacidades Fabric dedicadas",
                detail="El tenant no tiene capacidades Fabric (F SKU) visibles para esta cuenta, "
                "o todo el contenido corre en capacidades compartidas/Pro.",
                recommendation="Confirmar si el cliente ya adquirió capacidad Fabric o si el "
                "assessment corre con permisos insuficientes para verla.",
            )
        )
        return findings

    for cap in snapshot.capacities:
        name = cap.get("displayName", cap.get("id", "capacidad"))
        trend = cap.get("cu_trend", [])
        event_metrics = cap.get("capacity_events", {})
        experimental_metrics = cap.get("capacity_metrics_experimental", {})
        admins = cap.get("admins", [])

        if not admins:
            findings.append(
                Finding(
                    pillar=Pillar.CAPACITY, severity=Severity.CRITICAL,
                    title="Capacidad sin administradores asignados",
                    detail=f"La capacidad '{name}' no tiene ningún admin de capacidad configurado.",
                    recommendation="Asignar al menos un administrador de capacidad (idealmente un "
                    "grupo de seguridad, no una sola cuenta individual) para evitar orfandad operativa.",
                    resource=name,
                    control_id="CAP-ADMIN",
                )
            )
        elif len(admins) == 1:
            findings.append(
                Finding(
                    pillar=Pillar.CAPACITY, severity=Severity.WARNING,
                    title="Capacidad con un solo administrador",
                    detail=f"La capacidad '{name}' depende de un único admin ({admins[0]}).",
                    recommendation="Agregar al menos un segundo admin o, mejor, delegar la administración "
                    "a un grupo de seguridad de Entra ID para continuidad operativa.",
                    resource=name,
                    control_id="CAP-ADMIN",
                )
            )

        if event_metrics.get("overload_event_count", 0):
            findings.append(
                Finding(
                    pillar=Pillar.CAPACITY,
                    severity=Severity.CRITICAL,
                    title="Evento de sobrecarga de capacidad detectado",
                    detail=f"Fabric registró {event_metrics['overload_event_count']} transición(es) de sobrecarga para '{name}' en los eventos importados.",
                    recommendation="Revisar el período en Fabric Capacity Metrics, identificar las cargas concurrentes y evaluar optimización o ampliación de capacidad.",
                    resource=name,
                    evidence={"overload_events": event_metrics["overload_event_count"]},
                    control_id="CAP-OVERLOAD",
                )
            )

        throttled_operations = event_metrics.get("throttled_operation_count", 0)
        if throttled_operations:
            findings.append(
                Finding(
                    pillar=Pillar.CAPACITY,
                    severity=Severity.WARNING,
                    title="Operaciones afectadas por throttling",
                    detail=f"{throttled_operations} de {event_metrics.get('operation_count', 0)} operaciones importadas en '{name}' tuvieron demora por throttling.",
                    recommendation="Investigar concurrencia y consumo durante el período; priorizar cargas interactivas y reprogramar cargas background cuando sea posible.",
                    resource=name,
                    evidence={
                        "throttled_operations": throttled_operations,
                        "operation_count": event_metrics.get("operation_count", 0),
                        "event_start": event_metrics.get("event_start"),
                        "event_end": event_metrics.get("event_end"),
                    },
                    control_id="CAP-THROTTLING",
                )
            )

        failed_operations = event_metrics.get("failed_operation_count", 0)
        if failed_operations:
            findings.append(
                Finding(
                    pillar=Pillar.CAPACITY,
                    severity=Severity.INFO,
                    title="Operaciones fallidas observadas en eventos de capacidad",
                    detail=f"Se observaron {failed_operations} operaciones con estado fallido en '{name}'.",
                    recommendation="Correlacionar el período y estado con el historial de ejecución del workload; un fallo por sí solo no demuestra saturación de capacidad.",
                    resource=name,
                    evidence={"failed_operations": failed_operations},
                )
            )

        experimental_rows = experimental_metrics.get("rows", [])
        if experimental_rows:
            latest = experimental_rows[0]
            latest_utilization = latest.get("averageUtilization24hPct")
            latest_summary = (
                f"{latest_utilization}%"
                if isinstance(latest_utilization, (int, float))
                else "no estuvo disponible en el esquema consultado"
            )
            findings.append(
                Finding(
                    pillar=Pillar.CAPACITY,
                    severity=Severity.INFO,
                    title="Capacity Metrics consultado directamente (experimental)",
                    detail=(
                        f"Se obtuvieron {len(experimental_rows)} fila(s) informativas para "
                        f"'{name}'. La utilización más reciente reportada fue "
                        f"{latest_summary}."
                    ),
                    recommendation=(
                        "Usar estos datos como orientación y confirmar decisiones de sizing "
                        "con la aplicación Capacity Metrics o Capacity Events."
                    ),
                    resource=name,
                    evidence={
                        "row_count": len(experimental_rows),
                        "latest": latest,
                        "supported": False,
                    },
                )
            )

        numeric_trend = [
            point for point in trend
            if isinstance(point.get("interactivePct"), (int, float))
            and isinstance(point.get("backgroundPct"), (int, float))
        ]
        if not numeric_trend:
            findings.append(
                Finding(
                    pillar=Pillar.CAPACITY, severity=Severity.INFO,
                    title="Sin utilización calculable para esta capacidad",
                    detail=f"No hay ventanas con porcentajes de utilización calculables para '{name}'.",
                    recommendation="Proporcionar Capacity Summary events con baseCapacityUnits. Para SKU P, Fabric documenta que la utilización porcentual no puede calcularse cuando autoscale está habilitado.",
                    resource=name,
                )
            )
            continue

        trend = numeric_trend
        interactive_vals = [p["interactivePct"] for p in trend]
        background_vals = [p["backgroundPct"] for p in trend]
        throttled_days = sum(1 for p in trend if p.get("throttled"))
        max_interactive_delay = max(
            (p.get("interactiveDelayPct") for p in trend if p.get("interactiveDelayPct") is not None),
            default=None,
        )
        max_interactive_rejection = max(
            (p.get("interactiveRejectionPct") for p in trend if p.get("interactiveRejectionPct") is not None),
            default=None,
        )
        max_background_rejection = max(
            (p.get("backgroundRejectionPct") for p in trend if p.get("backgroundRejectionPct") is not None),
            default=None,
        )
        max_recovery_minutes = max(
            (p.get("estimatedRecoveryMinutes") for p in trend if p.get("estimatedRecoveryMinutes") is not None),
            default=None,
        )
        avg_interactive = sum(interactive_vals) / len(interactive_vals)
        avg_background = sum(background_vals) / len(background_vals)
        avg_total = avg_interactive + avg_background
        high_days = sum(1 for v in interactive_vals if v >= rules.cu_sustained_high_pct)

        if throttled_days > 0:
            findings.append(
                Finding(
                    pillar=Pillar.CAPACITY, severity=Severity.CRITICAL,
                    title="Throttling detectado en la capacidad",
                    detail=f"'{name}' tuvo señales de throttling en {throttled_days} día(s) del período observado "
                    f"(CU% interactivo promedio {avg_interactive:.0f}%).",
                    recommendation="Evaluar upgrade de SKU, activar autoscale, o redistribuir cargas "
                    "(mover procesos background a horarios de menor demanda / otra capacidad).",
                    resource=name,
                    evidence={
                        "throttled_days": throttled_days,
                        "avg_interactive_pct": round(avg_interactive, 1),
                        "max_interactive_delay_pct": max_interactive_delay,
                        "max_interactive_rejection_pct": max_interactive_rejection,
                        "max_background_rejection_pct": max_background_rejection,
                        "estimated_recovery_minutes": max_recovery_minutes,
                    },
                    control_id="CAP-THROTTLING",
                )
            )
        elif high_days >= rules.cu_sustained_high_days:
            findings.append(
                Finding(
                    pillar=Pillar.CAPACITY, severity=Severity.WARNING,
                    title="CU% interactivo sostenido alto",
                    detail=f"'{name}' estuvo en {rules.cu_sustained_high_pct}%+ de CU interactivo en "
                    f"{high_days} día(s) del período observado, sin throttling reportado aún.",
                    recommendation="Monitorear de cerca; si la tendencia continúa, considerar upgrade de "
                    "SKU antes de que ocurra throttling visible para usuarios.",
                    resource=name,
                    evidence={"high_days": high_days},
                    control_id="CAP-UTILIZATION",
                )
            )
        elif avg_total <= rules.cu_underutilized_pct:
            findings.append(
                Finding(
                    pillar=Pillar.CAPACITY, severity=Severity.INFO,
                    title="Capacidad con baja utilización observada",
                    detail=f"'{name}' (SKU {cap.get('sku', '?')}) promedia {avg_total:.0f}% de CU total "
                    "en el período analizado.",
                    recommendation="Evaluar downsize de SKU o consolidar workspaces desde otra capacidad "
                    "más pequeña para optimizar costo.",
                    resource=name,
                    evidence={"avg_total_pct": round(avg_total, 1), "sku": cap.get("sku")},
                )
            )
        else:
            findings.append(
                Finding(
                    pillar=Pillar.CAPACITY, severity=Severity.GOOD,
                    title="Utilización de capacidad saludable",
                    detail=f"'{name}' opera con CU% dentro de rango saludable "
                    f"(interactivo {avg_interactive:.0f}%, background {avg_background:.0f}%).",
                    resource=name,
                    control_id="CAP-WORKLOAD-BALANCE",
                )
            )

        if avg_total and (avg_background / avg_total * 100) >= rules.background_share_high_pct:
            findings.append(
                Finding(
                    pillar=Pillar.CAPACITY, severity=Severity.WARNING,
                    title="Alta proporción de consumo en operaciones background",
                    detail=f"En '{name}', el consumo background representa "
                    f"{(avg_background/avg_total*100):.0f}% del CU total.",
                    recommendation="Revisar scheduling de pipelines/refreshes: distribuir cargas "
                    "background fuera de horas pico interactivas, o activar Fabric Smoothing/autoscale "
                    "para absorber picos.",
                    resource=name,
                    control_id="CAP-WORKLOAD-BALANCE",
                )
            )

        if not cap.get("autoscale_enabled") and (throttled_days > 0 or high_days >= rules.cu_sustained_high_days):
            findings.append(
                Finding(
                    pillar=Pillar.CAPACITY, severity=Severity.INFO,
                    title="Autoscale no habilitado en capacidad con presión de consumo",
                    detail=f"'{name}' no tiene autoscale activado y muestra señales de presión de CU%.",
                    recommendation="Evaluar habilitar autoscale (Fabric Capacity Settings) como mitigación "
                    "de corto plazo mientras se decide un upgrade de SKU permanente.",
                    resource=name,
                )
            )

        if event_metrics.get("event_start") and event_metrics.get("event_end"):
            findings.append(
                Finding(
                    pillar=Pillar.CAPACITY,
                    severity=Severity.INFO,
                    title="Ventana de eventos de capacidad incluida",
                    detail=f"Se analizaron {event_metrics.get('summary_event_count', 0)} ventanas resumen y {event_metrics.get('operation_count', 0)} operaciones entre {event_metrics['event_start']} y {event_metrics['event_end']}.",
                    recommendation="Interpretar las señales como evidencia del período importado; los eventos no realizan backfill y no representan actividad anterior a su configuración.",
                    resource=name,
                    evidence={
                        "summary_windows": event_metrics.get("summary_event_count", 0),
                        "operations": event_metrics.get("operation_count", 0),
                        "event_start": event_metrics["event_start"],
                        "event_end": event_metrics["event_end"],
                    },
                )
            )

    return findings
