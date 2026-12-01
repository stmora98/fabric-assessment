"""Local web UI for the Fabric Tenant Assessment.

Run with `python -m fabric_assessment.webapp` (or the console script
`fabric-assessment-web`). Binds to 127.0.0.1 by default — this is meant to be
run on the operator's own machine, not exposed on a network.
"""
from __future__ import annotations

import argparse
import logging
import secrets
from pathlib import Path

from flask import Flask, abort, jsonify, redirect, render_template, request, send_from_directory, url_for

from . import __version__
from .job_manager import JobManager
from .preflight import is_valid_guid

logger = logging.getLogger(__name__)

TEMPLATES_DIR = Path(__file__).parent / "templates"
WEBAPP_TEMPLATES_DIR = TEMPLATES_DIR / "webapp"


def create_app(output_dir: Path, client_id: str | None = None) -> Flask:
    output_dir = output_dir.resolve()
    app = Flask(
        __name__,
        template_folder=str(TEMPLATES_DIR),
        static_folder=str(WEBAPP_TEMPLATES_DIR / "assets"),
        static_url_path="/assets",
    )
    job_manager = JobManager(output_dir)
    app.config["JOB_MANAGER"] = job_manager
    app.config["OUTPUT_DIR"] = output_dir
    app.config["AUTH_CLIENT_ID"] = client_id
    app.config["HISTORY_DELETE_TOKEN"] = secrets.token_urlsafe(32)

    @app.get("/")
    def index():
        return render_template(
            "webapp/index.html.j2",
            busy=job_manager.is_busy(),
            past_runs=job_manager.list_past_runs(),
            error=request.args.get("error"),
            notice=request.args.get("notice"),
            default_client_id=app.config["AUTH_CLIENT_ID"],
            history_delete_token=app.config["HISTORY_DELETE_TOKEN"],
            app_version=__version__,
        )

    @app.post("/runs/delete")
    def delete_runs():
        submitted_token = request.form.get("delete_token") or ""
        if not secrets.compare_digest(
            submitted_token,
            app.config["HISTORY_DELETE_TOKEN"],
        ):
            abort(400, description="Token de eliminación inválido.")
        try:
            deleted = job_manager.delete_past_runs(request.form.getlist("folders"))
        except (ValueError, RuntimeError) as exc:
            return redirect(url_for("index", error=str(exc)))
        return redirect(
            url_for(
                "index",
                notice=f"Se eliminaron {deleted} corrida(s) y sus archivos locales.",
            )
        )

    @app.post("/run")
    def start_run():
        demo = request.form.get("mode") == "demo"
        tenant_id = (request.form.get("tenant_id") or "").strip() or None
        client_id = (
            (request.form.get("client_id") or "").strip()
            or app.config["AUTH_CLIENT_ID"]
        )
        capacity_events_file = (request.form.get("capacity_events_file") or "").strip() or None
        capacity_eventhouse_auto = request.form.get("capacity_eventhouse_auto") == "on"
        try:
            capacity_events_lookback_days = int(
                request.form.get("capacity_events_lookback_days") or "7"
            )
        except ValueError:
            return redirect(
                url_for("index", error="La ventana de Eventhouse debe ser un número entre 1 y 30.")
            )
        if not 1 <= capacity_events_lookback_days <= 30:
            return redirect(
                url_for("index", error="La ventana de Eventhouse debe estar entre 1 y 30 días.")
            )
        resume = request.form.get("resume") == "on"
        data_notice_accepted = request.form.get("data_notice_accepted") == "on"

        if not demo and not tenant_id:
            return redirect(url_for("index", error="Tenant ID es requerido salvo en modo demo."))
        if not demo and not client_id:
            return redirect(
                url_for(
                    "index",
                    error="Client ID es requerido para autenticación delegada.",
                )
            )
        if not demo and not is_valid_guid(tenant_id):
            return redirect(url_for("index", error="Tenant ID debe ser un GUID válido."))
        if not demo and not is_valid_guid(client_id):
            return redirect(url_for("index", error="Client ID debe ser un GUID válido."))
        if not demo and not data_notice_accepted:
            return redirect(
                url_for(
                    "index",
                    error="Debes aceptar el aviso de tratamiento local de metadatos antes de continuar.",
                )
            )

        try:
            job = job_manager.start(
                demo=demo,
                tenant_id=tenant_id,
                client_id=client_id,
                capacity_events_file=capacity_events_file,
                capacity_eventhouse_auto=capacity_eventhouse_auto,
                capacity_events_lookback_days=capacity_events_lookback_days,
                resume=resume,
                data_notice_accepted=data_notice_accepted,
            )
        except RuntimeError as exc:
            return redirect(url_for("index", error=str(exc)))

        return redirect(url_for("run_status", job_id=job.id))

    @app.get("/run/<job_id>")
    def run_status(job_id: str):
        job = job_manager.get(job_id)
        if job is None:
            abort(404)
        return render_template("webapp/run.html.j2", job=job, app_version=__version__)

    @app.get("/api/run/<job_id>/status")
    def run_status_api(job_id: str):
        job = job_manager.get(job_id)
        if job is None:
            abort(404)
        return jsonify(
            {
                "status": job.status,
                "log_lines": job.log_lines[-500:],
                "device_code_message": job.device_code_message,
                "error": job.error,
                "health_score": job.health_score,
                "coverage_percent": job.coverage_percent,
                "confidence_percent": job.confidence_percent,
                "actionable_count": job.actionable_count,
                "critical_count": job.critical_count,
                "warning_count": job.warning_count,
                "result_paths": job.result_paths,
                "preflight_checks": job.preflight_checks,
                "resumed": job.resumed,
                "mode": "demo" if job.demo else "live",
                "phase": job.phase,
                "app_version": job.app_version,
            }
        )

    @app.get("/api/schema-discovery")
    def schema_discovery():
        return jsonify(
            {
                "error": (
                    "Schema discovery de Capacity Metrics no está soportado. "
                    "Usa Capacity Events para la ruta productiva del assessment."
                )
            }
        ), 410

    @app.get("/reports/<path:relpath>")
    def serve_report_file(relpath: str):
        # send_from_directory safely rejects path-traversal attempts (".."),
        # so this only ever serves files inside the configured output dir.
        return send_from_directory(output_dir, relpath)

    return app


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fabric-assessment-web",
        description="Interfaz web local para correr el Fabric Tenant Assessment de forma gráfica.",
    )
    parser.add_argument("--output-dir", default="out", help="Carpeta base donde guardar las ejecuciones.")
    parser.add_argument("--host", default="127.0.0.1", help="Host de bind (default: 127.0.0.1, solo local).")
    parser.add_argument("--port", type=int, default=5678)
    parser.add_argument(
        "--client-id",
        default=None,
        help="Application (client) ID opcional para precargar el formulario. "
        "También puede introducirse directamente en la interfaz.",
    )
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--version", action="version", version=__version__)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    app = create_app(Path(args.output_dir), client_id=args.client_id)
    url = f"http://{args.host}:{args.port}"
    print(f"Fabric Tenant Assessment {__version__} — interfaz web disponible en {url}")
    app.run(host=args.host, port=args.port, threaded=True, debug=args.debug)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
