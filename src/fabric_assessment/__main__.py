"""CLI entrypoint: `python -m fabric_assessment ...`"""
from __future__ import annotations

import argparse
import datetime as dt
import logging
import os
import sys
from pathlib import Path

from . import __version__, auth
from .checks import capacity, connectivity, governance, security, technical, workspaces
from .capacity_events import load_capacity_events
from .capacity_eventhouse import EventhouseError, collect_eventhouse_capacity_events
from .capacity_metrics import collect_experimental_capacity_metrics
from .checkpoint import AssessmentCheckpoint
from .collector import collect_live_snapshot
from .demo_data import build_demo_snapshot
from .fabric_api import FabricClient
from .findings import FindingCollector
from .preflight import require_success, run_preflight
from .report import write_all_outputs
from .rules import DEFAULT_RULES

CHECK_MODULES = [capacity, workspaces, security, connectivity, governance]
TECHNICAL_CHECK_MODULES = [technical]


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fabric_assessment",
        description="Assessment automatizado de solo lectura para tenants de Microsoft Fabric.",
    )
    parser.add_argument("--tenant-id", help="Tenant ID (GUID) de Entra ID del cliente a evaluar.")
    parser.add_argument(
        "--client-id",
        default=None,
        help="Application (client) ID de la app propia multi-tenant. "
        "También puede definirse con FABRIC_ASSESSMENT_CLIENT_ID.",
    )
    parser.add_argument(
        "--auth",
        choices=["device-code", "service-principal-certificate"],
        default="device-code",
        help="Modo de autenticación. 'device-code' (por defecto) muestra un código de un solo uso "
        "y abre el navegador para login delegado. El modo por certificado es avanzado. "
        "Ver docs/AUTH.md.",
    )
    parser.add_argument(
        "--capacity-events-file",
        default=None,
        help="Archivo JSON/JSONL exportado de Fabric capacity events para complementar el pilar de capacidad.",
    )
    parser.add_argument(
        "--capacity-eventhouse-auto",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Descubre y consulta automáticamente Eventhouse/KQL (default: habilitado).",
    )
    parser.add_argument(
        "--capacity-events-lookback-days",
        type=int,
        default=7,
        choices=range(1, 31),
        metavar="DAYS",
        help="Ventana de eventos a consultar en Eventhouse, entre 1 y 30 días (default: 7).",
    )
    parser.add_argument("--output-dir", default="out", help="Carpeta base de salida (default: out/)")
    parser.add_argument(
        "--checkpoint",
        default=None,
        help="Ruta del checkpoint (por defecto: <output-dir>/.assessment-checkpoint.json).",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Reanuda la recolección desde el checkpoint existente.",
    )
    parser.add_argument(
        "--demo", action="store_true",
        help="No se conecta a ningún tenant real; usa datos de muestra para validar el reporte.",
    )
    parser.add_argument(
        "--technical", action="store_true", default=True,
        help="Compatibilidad: el Nivel 2 se ejecuta siempre en la evaluación estándar.",
    )
    parser.add_argument(
        "--request-pacing-ms", type=int, default=250,
        help="Espera mínima (ms) entre cada llamada a la API, para correr el assessment "
        "(especialmente el Nivel 2) en horarios no críticos sin generar carga adicional "
        "sobre la capacidad del cliente. El valor predeterminado es 250 ms.",
    )
    parser.add_argument("--verbose", action="store_true", help="Logging detallado.")
    parser.add_argument("--version", action="version", version=__version__)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logger = logging.getLogger("fabric_assessment")

    if not args.demo and args.auth == "device-code" and not args.tenant_id:
        parser.error("--tenant-id es requerido salvo que uses --demo o autenticación por certificado")

    run_dir = Path(args.output_dir) / dt.datetime.now().strftime("%Y%m%d_%H%M%S")

    if args.demo:
        logger.info("Modo DEMO: usando datos de muestra, sin llamadas a ningún tenant real.")
        snapshot = build_demo_snapshot(technical_assessment=args.technical)
        tenant_label = "Tenant de muestra (--demo)"
    else:
        checkpoint_path = Path(args.checkpoint) if args.checkpoint else Path(args.output_dir) / ".assessment-checkpoint.json"
        if args.auth == "device-code":
            effective_client_id = args.client_id or os.environ.get(
                auth.PUBLIC_CLIENT_ID_ENV
            )
            checks = run_preflight(
                tenant_id=args.tenant_id,
                client_id=effective_client_id,
                output_dir=Path(args.output_dir),
                checkpoint_path=checkpoint_path,
                capacity_events_file=args.capacity_events_file,
            )
            for check in checks:
                logger.info(
                    "Preflight [%s] %s: %s",
                    check.status.upper(),
                    check.name,
                    check.detail,
                )
            require_success(checks)
        logger.info("Autenticando en modo '%s'...", args.auth)
        if args.auth == "device-code":
            result = auth.login_device_code(
                tenant_id=args.tenant_id,
                client_id=args.client_id,
                on_code=print,
            )
        else:
            result = auth.login_service_principal_certificate()
        logger.info("Autenticación exitosa. Recolectando datos de solo lectura del tenant...")

        logger.info(
            "Nivel 2 (salud técnica) incluido. Pacing configurado: %s ms entre llamadas.",
            args.request_pacing_ms,
        )
        client = FabricClient(
            access_token=result.access_token,
            fabric_access_token=result.fabric_access_token,
            capacity_access_token=result.capacity_access_token,
            min_request_interval_seconds=args.request_pacing_ms / 1000.0,
        )
        snapshot = collect_live_snapshot(
            client,
            checkpoint_path=checkpoint_path,
            resume=args.resume,
            checkpoint_tenant_key=f"{args.tenant_id or 'tenant'}|technical={args.technical}",
            technical_assessment=args.technical,
        )
        tenant_label = args.tenant_id or "tenant"

    snapshot.collection_status["capacity_metrics"] = {
        "status": "not_configured",
        "count": 0,
        "message": "El modo demo no consulta Capacity Metrics.",
    }
    if args.capacity_events_file:
        event_data, event_status = load_capacity_events(
            Path(args.capacity_events_file), snapshot.capacities
        )
        snapshot.collection_status["capacity_events"] = event_status
        snapshot.collection_status["capacity_metrics"] = event_status
        for capacity in snapshot.capacities:
            metrics = event_data.get(str(capacity.get("id", "")))
            if metrics:
                capacity["capacity_events"] = metrics
                capacity["cu_trend"] = metrics["cu_trend"]
    elif not args.demo:
        if args.capacity_eventhouse_auto:
            try:
                event_data, event_status = collect_eventhouse_capacity_events(
                    snapshot,
                    client,
                    result,
                    lookback_days=args.capacity_events_lookback_days,
                    on_code=print,
                )
            except (EventhouseError, RuntimeError, ValueError) as exc:
                event_data = {}
                event_status = {
                    "status": "failed",
                    "source": "eventhouse",
                    "count": 0,
                    "error": str(exc),
                }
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
                    collect_experimental_capacity_metrics(snapshot, result.access_token)
                )
        else:
            snapshot.collection_status["capacity_events"] = {
                "status": "not_configured",
                "source": "eventhouse",
                "count": 0,
                "message": "El autodiscovery de Eventhouse fue deshabilitado.",
            }
            snapshot.collection_status["capacity_metrics"] = (
                collect_experimental_capacity_metrics(snapshot, result.access_token)
            )

    active_check_modules = list(CHECK_MODULES)
    if args.technical:
        active_check_modules += TECHNICAL_CHECK_MODULES

    collector = FindingCollector()
    for module in active_check_modules:
        logger.info("Ejecutando checks: %s", module.__name__.rsplit(".", 1)[-1])
        collector.extend(module.run(snapshot, DEFAULT_RULES))

    paths = write_all_outputs(
        run_dir,
        snapshot,
        collector,
        tenant_label,
        run_metadata={
            "mode": "demo" if args.demo else "live",
            "resumed_from_checkpoint": args.resume,
            "data_notice_accepted": None,
            "invocation": "cli",
            "preflight_checks": (
                [check.to_dict() for check in checks]
                if not args.demo and args.auth == "device-code"
                else []
            ),
        },
    )
    if not args.demo:
        checkpoint_path = Path(args.checkpoint) if args.checkpoint else Path(args.output_dir) / ".assessment-checkpoint.json"
        AssessmentCheckpoint(checkpoint_path).clear()

    logger.info("Assessment completado. Health score: %s/100", collector.health_score())
    logger.info("Reporte completo: %s", paths["report"])
    logger.info("Resumen ejecutivo: %s", paths["executive_summary"])
    logger.info("Datos JSON: %s", paths["json"])
    logger.info("Hallazgos CSV: %s", paths["csv"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
