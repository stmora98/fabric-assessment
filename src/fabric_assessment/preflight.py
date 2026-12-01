"""Customer-facing validation performed before authentication."""
from __future__ import annotations

import os
import sys
import tempfile
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path


CONNECTIVITY_ENDPOINTS = {
    "Entra ID": "https://login.microsoftonline.com",
    "Power BI API": "https://api.powerbi.com",
    "Fabric API": "https://api.fabric.microsoft.com",
}


@dataclass(frozen=True)
class PreflightCheck:
    name: str
    status: str
    detail: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


class PreflightError(RuntimeError):
    pass


def is_valid_guid(value: str | None) -> bool:
    if not value:
        return False
    try:
        return str(uuid.UUID(value)) == value.lower()
    except ValueError:
        return False


def _check_endpoint(name: str, url: str, timeout_seconds: float) -> PreflightCheck:
    request = urllib.request.Request(url, method="HEAD")
    try:
        with urllib.request.urlopen(request, timeout=timeout_seconds):
            pass
    except urllib.error.HTTPError as exc:
        if exc.code not in {400, 401, 403, 404, 405}:
            return PreflightCheck(name, "fail", f"{url} respondió HTTP {exc.code}.")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return PreflightCheck(name, "fail", f"No se pudo alcanzar {url}: {exc}")
    return PreflightCheck(name, "pass", f"{url} es alcanzable.")


def run_preflight(
    *,
    tenant_id: str | None,
    client_id: str | None,
    output_dir: Path,
    checkpoint_path: Path,
    capacity_events_file: str | None = None,
    check_connectivity: bool = True,
) -> list[PreflightCheck]:
    checks = [
        PreflightCheck(
            "Python",
            "pass" if sys.version_info >= (3, 10) else "fail",
            f"Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}. "
            "Se requiere Python 3.10 o posterior.",
        ),
        PreflightCheck(
            "Tenant ID",
            "pass" if is_valid_guid(tenant_id) else "fail",
            "Tenant ID válido." if is_valid_guid(tenant_id) else "Tenant ID debe ser un GUID válido.",
        ),
        PreflightCheck(
            "Client ID",
            "pass" if is_valid_guid(client_id) else "fail",
            "Client ID válido." if is_valid_guid(client_id) else "Client ID debe ser un GUID válido.",
        ),
    ]

    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            prefix=".fabric-assessment-preflight-",
            dir=output_dir,
            delete=True,
        ):
            pass
        checks.append(PreflightCheck("Carpeta de salida", "pass", f"Escribible: {output_dir}"))
    except OSError as exc:
        checks.append(
            PreflightCheck("Carpeta de salida", "fail", f"No se puede escribir en {output_dir}: {exc}")
        )

    if "onedrive" in str(output_dir).lower():
        checks.append(
            PreflightCheck(
                "Sincronización de archivos",
                "warning",
                "La salida está dentro de OneDrive. La sincronización puede bloquear temporalmente "
                "checkpoints o carpetas; usa una ruta local si aparecen errores de acceso.",
            )
        )
    else:
        checks.append(
            PreflightCheck("Sincronización de archivos", "pass", "La salida no está dentro de OneDrive.")
        )

    checks.append(
        PreflightCheck(
            "Checkpoint",
            "warning" if checkpoint_path.exists() else "pass",
            (
                f"Existe un checkpoint en {checkpoint_path}; actívalo solo para reanudar el mismo tenant."
                if checkpoint_path.exists()
                else "No hay checkpoint pendiente."
            ),
        )
    )

    if capacity_events_file:
        events_path = Path(capacity_events_file)
        checks.append(
            PreflightCheck(
                "Capacity Events",
                "pass" if events_path.is_file() and os.access(events_path, os.R_OK) else "fail",
                (
                    f"Archivo legible: {events_path}"
                    if events_path.is_file() and os.access(events_path, os.R_OK)
                    else f"El archivo no existe o no es legible: {events_path}"
                ),
            )
        )

    if check_connectivity:
        with ThreadPoolExecutor(max_workers=len(CONNECTIVITY_ENDPOINTS)) as executor:
            futures = [
                executor.submit(_check_endpoint, name, url, 5.0)
                for name, url in CONNECTIVITY_ENDPOINTS.items()
            ]
            checks.extend(future.result() for future in futures)

    return checks


def require_success(checks: list[PreflightCheck]) -> None:
    failures = [check for check in checks if check.status == "fail"]
    if failures:
        detail = "; ".join(f"{check.name}: {check.detail}" for check in failures)
        raise PreflightError(f"Preflight fallido. {detail}")
