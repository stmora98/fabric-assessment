"""Historical run comparison ("Evolución") between assessments of the same
tenant.

Each run is written to `out/<timestamp>[_<job_id>]/Assessment_Data.json`
(see report.py / __main__.py / job_manager.py). To compare against the
previous run for the same tenant, this module scans sibling directories of
the current run under the same base output directory, finds the most recent
one (by folder name, which is timestamp-prefixed and thus sortable) whose
`tenant_label` matches, and loads its `Assessment_Data.json`.

No database, no external state — everything needed already lives in the
output folder structure created by every run.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger("fabric_assessment.history")

DATA_FILENAME = "Assessment_Data.json"


def _finding_key(finding: dict) -> tuple:
    """Stable identity for a finding across runs. Findings don't carry an
    explicit id, so (pillar, title, resource) is used — stable as long as
    check wording/resource naming doesn't change between runs, which holds
    for this codebase since titles are static strings per check branch."""
    return (finding.get("pillar"), finding.get("title"), finding.get("resource"))


def find_previous_run(current_run_dir: Path, tenant_label: str) -> Path | None:
    """Returns the Assessment_Data.json path of the most recent prior run
    for the same tenant, or None if there isn't one."""
    base_dir = current_run_dir.resolve().parent
    if not base_dir.exists():
        return None

    current_name = current_run_dir.resolve().name
    candidates = sorted(
        (d for d in base_dir.iterdir() if d.is_dir() and d.name != current_name),
        key=lambda d: d.name,
        reverse=True,
    )
    for candidate in candidates:
        data_path = candidate / DATA_FILENAME
        if not data_path.exists():
            continue
        try:
            data = json.loads(data_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("No se pudo leer %s: %s", data_path, exc)
            continue
        if data.get("tenant_label") == tenant_label:
            return data_path
    return None


@dataclass
class HistoryComparison:
    previous_run_label: str
    previous_score: int
    current_score: int
    score_delta: int
    resolved_findings: list[dict]
    new_findings: list[dict]
    persisting_critical_count: int

    def to_dict(self) -> dict:
        return {
            "previous_run_label": self.previous_run_label,
            "previous_score": self.previous_score,
            "current_score": self.current_score,
            "score_delta": self.score_delta,
            "resolved_findings": self.resolved_findings,
            "new_findings": self.new_findings,
            "persisting_critical_count": self.persisting_critical_count,
        }


def build_history_comparison(
    current_run_dir: Path,
    tenant_label: str,
    current_findings: list[dict],
    current_score: int,
) -> HistoryComparison | None:
    """Builds the run-over-run comparison, or None when there's no prior run
    for this tenant yet (e.g. first assessment)."""
    previous_data_path = find_previous_run(current_run_dir, tenant_label)
    if previous_data_path is None:
        return None

    try:
        previous_data = json.loads(previous_data_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("No se pudo leer %s: %s", previous_data_path, exc)
        return None

    previous_findings = previous_data.get("findings", [])
    previous_score = int(previous_data.get("health_score", 0))

    previous_keys = {_finding_key(f): f for f in previous_findings}
    current_keys = {_finding_key(f): f for f in current_findings}

    resolved = [f for key, f in previous_keys.items() if key not in current_keys]
    new = [f for key, f in current_keys.items() if key not in previous_keys]
    persisting_critical = sum(
        1 for key, f in current_keys.items()
        if key in previous_keys and f.get("severity") == "critical"
    )

    return HistoryComparison(
        previous_run_label=previous_data_path.parent.name,
        previous_score=previous_score,
        current_score=current_score,
        score_delta=current_score - previous_score,
        resolved_findings=resolved,
        new_findings=new,
        persisting_critical_count=persisting_critical,
    )
