"""Finding model and aggregation used by every check module."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Severity(str, Enum):
    CRITICAL = "critical"
    WARNING = "warning"
    INFO = "info"
    GOOD = "good"

    @property
    def weight(self) -> int:
        return {"critical": 3, "warning": 2, "info": 1, "good": 0}[self.value]


class Pillar(str, Enum):
    CAPACITY = "Capacidad"
    WORKSPACES = "Workspaces"
    SECURITY = "Seguridad"
    CONNECTIVITY = "Conectividad"
    GOVERNANCE = "Gobierno"
    TECHNICAL = "Salud Técnica (Nivel 2)"


@dataclass
class Finding:
    pillar: Pillar
    severity: Severity
    title: str
    detail: str
    recommendation: str = ""
    resource: str | None = None  # e.g. workspace name / capacity name
    evidence: dict = field(default_factory=dict)
    control_id: str | None = None

    def to_dict(self) -> dict:
        return {
            "pillar": self.pillar.value,
            "severity": self.severity.value,
            "title": self.title,
            "detail": self.detail,
            "recommendation": self.recommendation,
            "resource": self.resource,
            "evidence": self.evidence,
            "control_id": self.control_id,
        }


PILLAR_WEIGHTS = {
    Pillar.CAPACITY: 20,
    Pillar.WORKSPACES: 15,
    Pillar.SECURITY: 25,
    Pillar.CONNECTIVITY: 10,
    Pillar.GOVERNANCE: 15,
    Pillar.TECHNICAL: 15,
}

# Explicit control weights sum to each pillar budget above. A finding can
# reference a control; repeated findings for the same control only apply the
# highest observed severity once.
CONTROL_WEIGHTS = {
    "CAP-ADMIN": (Pillar.CAPACITY, 4, "Continuidad administrativa"),
    "CAP-OVERLOAD": (Pillar.CAPACITY, 4, "Sobrecarga"),
    "CAP-THROTTLING": (Pillar.CAPACITY, 4, "Throttling"),
    "CAP-UTILIZATION": (Pillar.CAPACITY, 5, "Utilización sostenida"),
    "CAP-WORKLOAD-BALANCE": (Pillar.CAPACITY, 2, "Balance de workloads"),
    "CAP-AUTOSCALE": (Pillar.CAPACITY, 1, "Autoscale"),
    "WS-CAPACITY": (Pillar.WORKSPACES, 4, "Asignación a capacidad"),
    "WS-ADMIN-COUNT": (Pillar.WORKSPACES, 4, "Administradores por workspace"),
    "WS-LIFECYCLE": (Pillar.WORKSPACES, 3, "Ciclo de vida"),
    "WS-NAMING": (Pillar.WORKSPACES, 2, "Convención de nombres"),
    "WS-DOMAINS": (Pillar.WORKSPACES, 2, "Asignación a dominios"),
    "SEC-ADMIN-MODEL": (Pillar.SECURITY, 10, "Administración mediante grupos"),
    "SEC-LABELING": (Pillar.SECURITY, 8, "Etiquetas de sensibilidad"),
    "SEC-EXTERNAL": (Pillar.SECURITY, 7, "Compartición externa"),
    "CON-GATEWAY-HEALTH": (Pillar.CONNECTIVITY, 6, "Salud de gateways"),
    "CON-RESILIENCE": (Pillar.CONNECTIVITY, 4, "Resiliencia de conectividad"),
    "GOV-BASELINE": (Pillar.GOVERNANCE, 5, "Controles base de tenant"),
    "GOV-AUDIT": (Pillar.GOVERNANCE, 5, "Auditoría"),
    "GOV-GIT": (Pillar.GOVERNANCE, 2, "Integración con Git"),
    "GOV-PIPELINES": (Pillar.GOVERNANCE, 3, "Deployment pipelines"),
    "TECH-REFRESH-RELIABILITY": (Pillar.TECHNICAL, 7, "Confiabilidad de refrescos"),
    "TECH-REFRESH-DURATION": (Pillar.TECHNICAL, 4, "Duración de refrescos"),
    "TECH-STALE": (Pillar.TECHNICAL, 2, "Actualidad de datos"),
    "TECH-SIZE": (Pillar.TECHNICAL, 2, "Tamaño de modelos"),
}

SEVERITY_FACTORS = {
    Severity.CRITICAL: 1.0,
    Severity.WARNING: 0.6,
    Severity.INFO: 0.0,
    Severity.GOOD: 0.0,
}


class FindingCollector:
    """Accumulates findings across all check modules and provides summaries
    used by the executive summary and per-pillar blades in the report."""

    def __init__(self) -> None:
        self._findings: list[Finding] = []

    def add(self, finding: Finding) -> None:
        self._findings.append(finding)

    def extend(self, findings: list[Finding]) -> None:
        self._findings.extend(findings)

    @property
    def all(self) -> list[Finding]:
        return sorted(self._findings, key=lambda f: -f.severity.weight)

    def by_pillar(self, pillar: Pillar) -> list[Finding]:
        return [f for f in self.all if f.pillar == pillar]

    def counts_by_severity(self) -> dict[str, int]:
        counts = {s.value: 0 for s in Severity}
        for f in self._findings:
            counts[f.severity.value] += 1
        return counts

    def counts_by_pillar(self) -> dict[str, dict[str, int]]:
        result: dict[str, dict[str, int]] = {}
        for pillar in Pillar:
            pillar_findings = self.by_pillar(pillar)
            result[pillar.value] = {s.value: 0 for s in Severity}
            for f in pillar_findings:
                result[pillar.value][f.severity.value] += 1
        return result

    def health_score(self) -> int:
        return int(self.scorecard()["score"])

    def scorecard(self) -> dict:
        """Return the control-weighted score and a traceable deduction ledger."""
        strongest_by_control: dict[str, Finding] = {}
        unmapped: list[Finding] = []
        for finding in self._findings:
            if finding.severity not in {Severity.CRITICAL, Severity.WARNING}:
                continue
            if not finding.control_id or finding.control_id not in CONTROL_WEIGHTS:
                unmapped.append(finding)
                continue
            current = strongest_by_control.get(finding.control_id)
            if current is None or finding.severity.weight > current.severity.weight:
                strongest_by_control[finding.control_id] = finding

        deductions: list[dict] = []
        pillar_deductions = {pillar: 0.0 for pillar in Pillar}
        for control_id, finding in strongest_by_control.items():
            pillar, weight, label = CONTROL_WEIGHTS[control_id]
            deduction = weight * SEVERITY_FACTORS[finding.severity]
            pillar_deductions[pillar] += deduction
            deductions.append(
                {
                    "control_id": control_id,
                    "control": label,
                    "pillar": pillar.value,
                    "severity": finding.severity.value,
                    "weight": weight,
                    "deduction": round(deduction, 1),
                    "finding": finding.title,
                }
            )

        # New actionable checks must not silently escape scoring before they
        # receive a control ID.
        for finding in unmapped:
            fallback = 5.0 if finding.severity == Severity.CRITICAL else 2.0
            pillar_deductions[finding.pillar] += fallback
            deductions.append(
                {
                    "control_id": "UNMAPPED",
                    "control": "Control pendiente de clasificación",
                    "pillar": finding.pillar.value,
                    "severity": finding.severity.value,
                    "weight": fallback,
                    "deduction": fallback,
                    "finding": finding.title,
                }
            )

        pillars = []
        total_score = 0.0
        for pillar, weight in PILLAR_WEIGHTS.items():
            deduction = min(float(weight), pillar_deductions[pillar])
            score = weight - deduction
            total_score += score
            pillars.append(
                {
                    "pillar": pillar.value,
                    "weight": weight,
                    "deduction": round(deduction, 1),
                    "score": round(score, 1),
                }
            )

        deductions_by_control = {
            item["control_id"]: item
            for item in deductions
            if item["control_id"] != "UNMAPPED"
        }
        controls = []
        for control_id, (pillar, weight, label) in CONTROL_WEIGHTS.items():
            deduction = deductions_by_control.get(control_id, {}).get("deduction", 0.0)
            controls.append(
                {
                    "control_id": control_id,
                    "control": label,
                    "pillar": pillar.value,
                    "weight": weight,
                    "deduction": deduction,
                    "score": round(weight - deduction, 1),
                    "status": deductions_by_control.get(control_id, {}).get(
                        "severity", "pass"
                    ),
                }
            )

        return {
            "score": int(max(0.0, total_score) + 0.5),
            "exact_score": round(max(0.0, total_score), 1),
            "pillars": pillars,
            "controls": controls,
            "deductions": sorted(
                deductions,
                key=lambda item: (-item["deduction"], item["control_id"]),
            ),
            "method": "control-weighted-v2",
        }

    def to_list(self) -> list[dict]:
        return [f.to_dict() for f in self.all]
