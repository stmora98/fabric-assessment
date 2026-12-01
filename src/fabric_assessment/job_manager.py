"""Runs assessments in a background thread so the local web UI can show live
progress via polling, instead of blocking an HTTP request for minutes.

Only one assessment runs at a time by design — this is a single-operator
local tool, not a multi-tenant service, so we keep concurrency handling
trivial and avoid interleaved logs from parallel runs.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import shutil
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__, auth
from .capacity_events import load_capacity_events
from .capacity_eventhouse import EventhouseError, collect_eventhouse_capacity_events
from .capacity_metrics import collect_experimental_capacity_metrics
from .checks import capacity, connectivity, governance, security, technical, workspaces
from .checkpoint import AssessmentCheckpoint
from .collector import collect_live_snapshot
from .demo_data import build_demo_snapshot
from .fabric_api import FabricClient
from .findings import FindingCollector
from .preflight import require_success, run_preflight
from .report import write_all_outputs
from .rules import DEFAULT_RULES

CHECK_MODULES = [capacity, workspaces, security, connectivity, governance, technical]


@dataclass
class Job:
    id: str
    tenant_label: str
    status: str = "running"  # running | done | error
    log_lines: list[str] = field(default_factory=list)
    device_code_message: str | None = None
    error: str | None = None
    health_score: int | None = None
    result_paths: dict[str, str] = field(default_factory=dict)  # relative to output base dir
    preflight_checks: list[dict[str, str]] = field(default_factory=list)
    resumed: bool = False
    demo: bool = False
    phase: str = "starting"
    coverage_percent: int | None = None
    confidence_percent: int | None = None
    actionable_count: int = 0
    critical_count: int = 0
    warning_count: int = 0
    app_version: str = __version__
    created_at: str = field(default_factory=lambda: dt.datetime.now().strftime("%d/%m/%Y %H:%M"))


class _JobLogHandler(logging.Handler):
    def __init__(self, job: Job) -> None:
        super().__init__()
        self.job = job

    def emit(self, record: logging.LogRecord) -> None:
        self.job.log_lines.append(self.format(record))


class JobManager:
    def __init__(self, base_output_dir: Path) -> None:
        self.base_output_dir = base_output_dir
        self.base_output_dir.mkdir(parents=True, exist_ok=True)
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._active_job_id: str | None = None

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def is_busy(self) -> bool:
        with self._lock:
            if not self._active_job_id:
                return False
            active = self._jobs.get(self._active_job_id)
            return bool(active and active.status == "running")

    def list_past_runs(self) -> list[dict]:
        runs: list[tuple[float, dict[str, str | None]]] = []
        if not self.base_output_dir.exists():
            return []
        for d in self.base_output_dir.iterdir():
            report = d / "Assessment_Report.html"
            if not d.is_dir() or not report.exists():
                continue
            report_mtime = report.stat().st_mtime
            tenant_label = None
            health_score = None
            coverage_percent = None
            app_version = None
            try:
                data = json.loads((d / "Assessment_Data.json").read_text(encoding="utf-8"))
                tenant_label = data.get("tenant_label")
                health_score = data.get("health_score")
                coverage_percent = data.get("coverage_percent")
                app_version = data.get("app_version")
            except Exception:  # noqa: BLE001 — best-effort enrichment only
                pass
            runs.append((
                report_mtime,
                {
                    "folder": d.name,
                    "mtime": dt.datetime.fromtimestamp(report_mtime).strftime("%d/%m/%Y %H:%M"),
                    "tenant_label": tenant_label,
                    "health_score": health_score,
                    "coverage_percent": coverage_percent,
                    "app_version": app_version,
                    "has_diagnostics": (d / "Run_Diagnostics.json").exists(),
                },
            ))
        runs.sort(key=lambda item: item[0], reverse=True)
        return [run for _, run in runs[:50]]

    def delete_past_runs(self, folders: list[str]) -> int:
        if self.is_busy():
            raise RuntimeError(
                "No se puede eliminar el historial mientras hay un assessment en ejecución."
            )
        selected = list(dict.fromkeys(folders))
        if not selected:
            raise ValueError("Selecciona al menos una corrida para eliminar.")

        base_dir = self.base_output_dir.resolve()
        targets: list[Path] = []
        for folder in selected:
            if not folder or Path(folder).name != folder or folder in {".", ".."}:
                raise ValueError("La selección contiene una carpeta de corrida inválida.")
            target = (base_dir / folder).resolve()
            if target.parent != base_dir:
                raise ValueError("La selección contiene una ruta fuera de la carpeta de resultados.")
            if not target.is_dir() or not (target / "Assessment_Report.html").is_file():
                raise ValueError(f"La corrida '{folder}' no existe o no es un resultado válido.")
            targets.append(target)

        deleted = 0
        for target in targets:
            try:
                shutil.rmtree(target)
            except OSError as exc:
                raise RuntimeError(
                    f"No se pudo eliminar la corrida '{target.name}' después de eliminar "
                    f"{deleted} corrida(s): {exc}"
                ) from exc
            deleted += 1
        return deleted

    def start(
        self,
        *,
        demo: bool,
        tenant_id: str | None,
        client_id: str | None,
        capacity_events_file: str | None,
        capacity_eventhouse_auto: bool = True,
        capacity_events_lookback_days: int = 7,
        resume: bool = False,
        data_notice_accepted: bool = False,
    ) -> Job:
        if self.is_busy():
            raise RuntimeError("Ya hay un assessment en ejecución. Espera a que termine antes de iniciar otro.")

        job_id = uuid.uuid4().hex[:8]
        tenant_label = "Tenant de muestra (--demo)" if demo else (tenant_id or "tenant")
        job = Job(id=job_id, tenant_label=tenant_label, resumed=resume, demo=demo)
        self._jobs[job_id] = job
        with self._lock:
            self._active_job_id = job_id

        thread = threading.Thread(
            target=self._run,
            args=(
                job,
                demo,
                tenant_id,
                client_id,
                capacity_events_file,
                capacity_eventhouse_auto,
                capacity_events_lookback_days,
                resume,
                data_notice_accepted,
            ),
            daemon=True,
        )
        thread.start()
        return job

    def _run(
        self,
        job: Job,
        demo: bool,
        tenant_id: str | None,
        client_id: str | None,
        capacity_events_file: str | None,
        capacity_eventhouse_auto: bool,
        capacity_events_lookback_days: int,
        resume: bool,
        data_notice_accepted: bool,
    ) -> None:
        logger = logging.getLogger("fabric_assessment")
        handler = _JobLogHandler(job)
        handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%H:%M:%S"))
        logger.addHandler(handler)
        previous_level = logger.level
        logger.setLevel(logging.INFO)
        run_dir: Path | None = None
        try:
            if demo:
                job.phase = "collection"
                logger.info("Modo DEMO: usando datos de muestra, sin llamadas a ningún tenant real.")
                snapshot = build_demo_snapshot(technical_assessment=True)
            else:
                job.phase = "preflight"
                checkpoint_path = self.base_output_dir / ".assessment-checkpoint.json"
                checks = run_preflight(
                    tenant_id=tenant_id,
                    client_id=client_id,
                    output_dir=self.base_output_dir,
                    checkpoint_path=checkpoint_path,
                    capacity_events_file=capacity_events_file,
                )
                job.preflight_checks = [check.to_dict() for check in checks]
                for check in checks:
                    logger.info(
                        "Preflight [%s] %s: %s",
                        check.status.upper(),
                        check.name,
                        check.detail,
                    )
                require_success(checks)
                job.phase = "authentication"
                logger.info("Autenticando mediante código de dispositivo...")

                def _on_code(message: str) -> None:
                    job.device_code_message = message
                    logger.info(message)

                result = auth.login_device_code(
                    tenant_id=tenant_id,
                    client_id=client_id,
                    on_code=_on_code,
                )
                job.device_code_message = None
                logger.info("Autenticación exitosa. Recolectando datos de solo lectura del tenant...")
                job.phase = "collection"
                client = FabricClient(
                    access_token=result.access_token,
                    fabric_access_token=result.fabric_access_token,
                    capacity_access_token=result.capacity_access_token,
                )
                snapshot = collect_live_snapshot(
                    client,
                    checkpoint_path=checkpoint_path,
                    resume=resume,
                    checkpoint_tenant_key=f"{tenant_id or 'tenant'}|technical=true",
                    technical_assessment=True,
                )

            if capacity_events_file:
                event_data, event_status = load_capacity_events(
                    Path(capacity_events_file), snapshot.capacities
                )
                snapshot.collection_status["capacity_events"] = event_status
                snapshot.collection_status["capacity_metrics"] = event_status
                for capacity_record in snapshot.capacities:
                    metrics = event_data.get(str(capacity_record.get("id", "")))
                    if metrics:
                        capacity_record["capacity_events"] = metrics
                        capacity_record["cu_trend"] = metrics["cu_trend"]
            elif not demo:
                if capacity_eventhouse_auto:
                    job.phase = "collection"
                    try:
                        event_data, event_status = collect_eventhouse_capacity_events(
                            snapshot,
                            client,
                            result,
                            lookback_days=capacity_events_lookback_days,
                            on_code=_on_code,
                        )
                    except (EventhouseError, RuntimeError, ValueError) as exc:
                        event_data = {}
                        event_status = {
                            "status": "failed",
                            "source": "eventhouse",
                            "count": 0,
                            "error": str(exc),
                        }
                    finally:
                        job.device_code_message = None
                    snapshot.collection_status["capacity_events"] = event_status
                    if event_status["status"] in {"success", "partial"}:
                        snapshot.collection_status["capacity_metrics"] = event_status
                        for capacity_record in snapshot.capacities:
                            metrics = event_data.get(str(capacity_record.get("id", "")))
                            if metrics:
                                capacity_record["capacity_events"] = metrics
                                capacity_record["cu_trend"] = metrics["cu_trend"]
                    else:
                        logger.warning(
                            "Eventhouse no proporcionó eventos utilizables: %s",
                            event_status.get("error") or event_status.get("message"),
                        )
                        snapshot.collection_status["capacity_metrics"] = (
                            collect_experimental_capacity_metrics(
                                snapshot,
                                result.access_token,
                            )
                        )
                else:
                    snapshot.collection_status["capacity_events"] = {
                        "status": "not_configured",
                        "source": "eventhouse",
                        "count": 0,
                        "message": "El autodiscovery de Eventhouse fue deshabilitado.",
                    }
                    snapshot.collection_status["capacity_metrics"] = (
                        collect_experimental_capacity_metrics(
                            snapshot,
                            result.access_token,
                        )
                    )
            else:
                snapshot.collection_status.setdefault(
                    "capacity_metrics",
                    {
                        "status": "not_configured",
                        "count": 0,
                        "message": "El modo demo no consulta Capacity Metrics.",
                    },
                )

            job.phase = "analysis"
            collector = FindingCollector()
            for module in CHECK_MODULES:
                logger.info("Ejecutando checks: %s", module.__name__.rsplit(".", 1)[-1])
                collector.extend(module.run(snapshot, DEFAULT_RULES))

            job.phase = "reporting"
            run_dir = self.base_output_dir / f"{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}_{job.id}"
            paths = write_all_outputs(
                run_dir,
                snapshot,
                collector,
                job.tenant_label,
                run_metadata={
                    "mode": "demo" if demo else "live",
                    "resumed_from_checkpoint": resume,
                    "data_notice_accepted": data_notice_accepted,
                    "invocation": "webapp",
                    "preflight_checks": job.preflight_checks,
                },
            )
            if not demo:
                AssessmentCheckpoint(self.base_output_dir / ".assessment-checkpoint.json").clear()

            job.result_paths = {
                key: str(path.relative_to(self.base_output_dir)).replace("\\", "/")
                for key, path in paths.items()
            }
            assessment_data = json.loads(paths["json"].read_text(encoding="utf-8"))
            finding_counts = {
                severity: sum(
                    1
                    for finding in assessment_data.get("findings", [])
                    if finding.get("severity") == severity
                )
                for severity in ("critical", "warning")
            }
            job.health_score = assessment_data.get("health_score")
            job.coverage_percent = assessment_data.get("coverage_percent")
            job.confidence_percent = assessment_data.get("scorecard", {}).get(
                "confidence_percent"
            )
            job.critical_count = finding_counts["critical"]
            job.warning_count = finding_counts["warning"]
            job.actionable_count = job.critical_count + job.warning_count
            job.phase = "done"
            job.status = "done"
            logger.info("Assessment completado. Health score: %s/100", job.health_score)
        except Exception as exc:  # noqa: BLE001 — surfaced to the UI, not a crash
            logger.exception("Error durante el assessment")
            job.phase = "error"
            job.status = "error"
            job.error = str(exc)
            if run_dir and run_dir.exists() and not any(run_dir.iterdir()):
                try:
                    run_dir.rmdir()
                except OSError as cleanup_error:
                    logger.warning(
                        "No se pudo eliminar la carpeta vacía de la corrida fallida %s: %s",
                        run_dir,
                        cleanup_error,
                    )
        finally:
            logger.removeHandler(handler)
            logger.setLevel(previous_level)
            with self._lock:
                if self._active_job_id == job.id:
                    self._active_job_id = None
