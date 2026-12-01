"""Plain-language, non-technical summary for business stakeholders.

Everything else in this project (findings, action plan, executive summary)
assumes a technical reader who understands CU%, SKUs, throttling, gateways,
etc. This module translates the same underlying data into a narrative a
sponsor, business owner, or executive can read without a glossary:

- Overall status in words (not just a 0-100 score)
- A short plain-language narrative paragraph
- Top business risks (rephrased, no jargon)
- Top quick wins (from the action plan) framed as "easy fixes"
- Recommended next steps

It deliberately does NOT reuse Finding.detail/evidence (too technical) and
instead builds new sentences from title/pillar/severity plus a small
business-impact lookup per pillar.
"""
from __future__ import annotations

from .findings import Pillar, Severity

# What a non-technical reader cares about per pillar: not "what Fabric
# feature", but "what could go wrong for the business".
_PILLAR_BUSINESS_IMPACT = {
    Pillar.CAPACITY.value: "rendimiento y disponibilidad del servicio para los usuarios finales",
    Pillar.WORKSPACES.value: "organización, colaboración y control de acceso a la información",
    Pillar.SECURITY.value: "riesgo de exposición o pérdida de datos sensibles",
    Pillar.CONNECTIVITY.value: "conexión confiable con los sistemas de datos existentes",
    Pillar.GOVERNANCE.value: "cumplimiento normativo y control administrativo",
}

_PILLAR_PLAIN_NAME = {
    Pillar.CAPACITY.value: "Capacidad del servicio",
    Pillar.WORKSPACES.value: "Organización del contenido",
    Pillar.SECURITY.value: "Seguridad de la información",
    Pillar.CONNECTIVITY.value: "Conectividad con otros sistemas",
    Pillar.GOVERNANCE.value: "Gobierno y cumplimiento",
}


def _overall_status(health_score: int | None) -> dict:
    if health_score is None:
        return {
            "label": "No disponible",
            "css_class": "warning",
            "summary": "no hay suficientes fuentes disponibles para concluir el estado general.",
        }
    if health_score >= 80:
        return {
            "label": "Saludable",
            "css_class": "good",
            "summary": "el entorno está en buen estado general, sin riesgos urgentes.",
        }
    if health_score >= 50:
        return {
            "label": "Requiere atención",
            "css_class": "warning",
            "summary": "el entorno funciona, pero hay puntos que conviene corregir pronto para "
            "evitar problemas a futuro.",
        }
    return {
        "label": "Crítico",
        "css_class": "critical",
        "summary": "se identificaron riesgos importantes que podrían afectar el servicio o la "
        "seguridad de la información si no se atienden pronto.",
    }


def _plain_risk(finding: dict) -> dict:
    pillar = finding.get("pillar", "")
    return {
        "area": _PILLAR_PLAIN_NAME.get(pillar, pillar),
        "impact": _PILLAR_BUSINESS_IMPACT.get(pillar, "operación general del servicio"),
        "what": finding.get("title", ""),
        "why_it_matters": finding.get("recommendation") or finding.get("title", ""),
    }


def build_stakeholder_summary(
    health_score: int | None,
    counts_by_severity: dict[str, int],
    all_findings: list[dict],
    action_plan: dict,
    tenant_label: str,
    history: dict | None = None,
) -> dict:
    """Builds the plain-language narrative shown in Stakeholder_Summary.html."""
    status = _overall_status(health_score)

    # Top risks: highest-severity actionable findings, most important first.
    actionable = [f for f in all_findings if f.get("severity") != Severity.GOOD.value]
    weight = {"critical": 3, "warning": 2, "info": 1}
    actionable.sort(key=lambda f: -weight.get(f.get("severity"), 0))
    top_risks = [_plain_risk(f) for f in actionable[:3]]

    quick_wins = action_plan.get("Quick Win", [])[:3]
    top_quick_wins = [
        {
            "area": _PILLAR_PLAIN_NAME.get(item.get("pillar"), item.get("pillar")),
            "what": item.get("title", ""),
            "action": item.get("recommendation") or item.get("title", ""),
        }
        for item in quick_wins
    ]

    next_steps = [
        "Compartir este resumen con el equipo técnico y priorizar los riesgos críticos listados.",
        "Ejecutar las acciones rápidas (Quick Wins) — suelen resolverse en poco tiempo y con bajo "
        "esfuerzo.",
        "Agendar una nueva evaluación en 30-60 días para medir el progreso.",
    ]
    if history:
        delta = history.get("score_delta", 0)
        if delta > 0:
            trend_sentence = (
                f"Desde la última evaluación, el estado general mejoró "
                f"({history['previous_score']} → {history['current_score']} puntos)."
            )
        elif delta < 0:
            trend_sentence = (
                f"Desde la última evaluación, el estado general empeoró "
                f"({history['previous_score']} → {history['current_score']} puntos) — se "
                "recomienda revisar qué cambió."
            )
        else:
            trend_sentence = "El estado general se mantuvo igual desde la última evaluación."
    else:
        trend_sentence = None

    narrative = (
        f"Se evaluó el entorno de {tenant_label} de forma automatizada y sin realizar ningún "
        f"cambio de configuración. En resumen, {status['summary']} "
        f"Se encontraron {counts_by_severity.get('critical', 0)} puntos críticos y "
        f"{counts_by_severity.get('warning', 0)} advertencias que ameritan seguimiento, junto "
        f"con {counts_by_severity.get('good', 0)} prácticas que ya están bien implementadas."
    )

    return {
        "status": status,
        "narrative": narrative,
        "trend_sentence": trend_sentence,
        "top_risks": top_risks,
        "top_quick_wins": top_quick_wins,
        "next_steps": next_steps,
        "health_score": health_score,
        "tenant_label": tenant_label,
    }
