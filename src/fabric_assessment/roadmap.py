"""Prioritized action plan derived from findings.

Classifies every actionable Finding (critical/warning/info — 'good' findings
never need action) into an Impact x Effort quadrant so the report can surface
a "do this first" plan instead of a flat list of hallazgos:

- Quick Win:      high/medium impact, low effort  -> do first
- Estrategico:     high impact, medium/high effort  -> plan and staff
- Housekeeping:    low impact, low effort           -> batch and clean up
- Monitorear:      low impact, medium/high effort    -> track, revisit later

Impact comes directly from Finding.severity (critical > warning > info).
Effort is estimated heuristically from the pillar and keywords in the
recommendation/title, since individual checks don't carry an explicit effort
field. This keeps every check module free of new required fields while still
giving a useful prioritization signal.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from .findings import Finding, Severity

# Keywords that suggest a recommendation is comparatively high-effort (needs
# planning, budget, or cross-team coordination) vs. a quick configuration
# change a single admin can do in minutes.
_HIGH_EFFORT_KEYWORDS = (
    "upgrade de sku", "migrar", "migración", "redistribuir cargas",
    "certificado", "key vault", "pipeline automatizado", "automatización",
    "rediseñar", "reestructurar", "renegociar", "capacitar", "capacitación",
)
_MEDIUM_EFFORT_KEYWORDS = (
    "revisar", "evaluar", "monitorear", "consolidar", "definir", "documentar",
    "acordar", "coordinar",
)
_LOW_EFFORT_KEYWORDS = (
    "asignar", "agregar", "habilitar", "activar", "configurar", "renombrar",
    "eliminar", "mover", "deshabilitar", "otorgar", "delegar",
)


class Effort(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Quadrant(str, Enum):
    QUICK_WIN = "Quick Win"
    STRATEGIC = "Estratégico"
    HOUSEKEEPING = "Housekeeping"
    MONITOR = "Monitorear"


_QUADRANT_ORDER = {
    Quadrant.QUICK_WIN: 0,
    Quadrant.STRATEGIC: 1,
    Quadrant.HOUSEKEEPING: 2,
    Quadrant.MONITOR: 3,
}


def _estimate_effort(finding: Finding) -> Effort:
    text = f"{finding.recommendation} {finding.title}".lower()
    if any(kw in text for kw in _HIGH_EFFORT_KEYWORDS):
        return Effort.HIGH
    if any(kw in text for kw in _MEDIUM_EFFORT_KEYWORDS):
        return Effort.MEDIUM
    if any(kw in text for kw in _LOW_EFFORT_KEYWORDS):
        return Effort.LOW
    # Default by severity when no keyword matched: critical findings tend to
    # need real work (else they wouldn't be critical), info notes tend to be
    # cheap hygiene fixes.
    return {
        Severity.CRITICAL: Effort.MEDIUM,
        Severity.WARNING: Effort.MEDIUM,
        Severity.INFO: Effort.LOW,
        Severity.GOOD: Effort.LOW,
    }[finding.severity]


def _quadrant(severity: Severity, effort: Effort) -> Quadrant:
    high_impact = severity in (Severity.CRITICAL, Severity.WARNING)
    if high_impact and effort == Effort.LOW:
        return Quadrant.QUICK_WIN
    if high_impact:
        return Quadrant.STRATEGIC
    if effort == Effort.LOW:
        return Quadrant.HOUSEKEEPING
    return Quadrant.MONITOR


@dataclass
class ActionItem:
    finding: Finding
    effort: Effort
    quadrant: Quadrant

    def to_dict(self) -> dict:
        return {
            **self.finding.to_dict(),
            "effort": self.effort.value,
            "quadrant": self.quadrant.value,
        }


@dataclass
class ActionPlan:
    items_by_quadrant: dict[str, list[ActionItem]] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            quadrant: [item.to_dict() for item in items]
            for quadrant, items in self.items_by_quadrant.items()
        }


def build_action_plan(findings: list[Finding]) -> ActionPlan:
    """Builds a quadrant-grouped, priority-ordered action plan from findings.

    Only actionable findings (not 'good') are included. Within each quadrant,
    items are ordered by severity weight (critical first).
    """
    buckets: dict[Quadrant, list[ActionItem]] = {q: [] for q in Quadrant}
    for finding in findings:
        if finding.severity == Severity.GOOD:
            continue
        effort = _estimate_effort(finding)
        quadrant = _quadrant(finding.severity, effort)
        buckets[quadrant].append(ActionItem(finding=finding, effort=effort, quadrant=quadrant))

    for quadrant in buckets:
        buckets[quadrant].sort(key=lambda item: -item.finding.severity.weight)

    ordered = {
        quadrant.value: buckets[quadrant]
        for quadrant in sorted(Quadrant, key=lambda q: _QUADRANT_ORDER[q])
    }
    return ActionPlan(items_by_quadrant=ordered)
