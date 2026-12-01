"""Durable, token-free checkpoints for resumable assessments."""
from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .collector import TenantSnapshot

CHECKPOINT_SCHEMA_VERSION = 1
logger = logging.getLogger("fabric_assessment.checkpoint")


class CheckpointError(ValueError):
    """Raised when a checkpoint cannot be safely loaded."""


class AssessmentCheckpoint:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self, tenant_key: str) -> tuple["TenantSnapshot", set[str]]:
        from .collector import TenantSnapshot

        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return TenantSnapshot(), set()
        except (OSError, json.JSONDecodeError) as exc:
            raise CheckpointError(f"No se pudo leer el checkpoint {self.path}: {exc}") from exc

        if payload.get("schema_version") != CHECKPOINT_SCHEMA_VERSION:
            raise CheckpointError("El checkpoint usa una versión incompatible.")
        if payload.get("tenant_key") != tenant_key:
            raise CheckpointError("El checkpoint pertenece a otro tenant o configuración.")

        snapshot_data = payload.get("snapshot")
        completed = payload.get("completed_sources")
        if not isinstance(snapshot_data, dict) or not isinstance(completed, list):
            raise CheckpointError("El checkpoint está incompleto o malformado.")

        fields = {field: snapshot_data.get(field, []) for field in TenantSnapshot.__dataclass_fields__}
        return TenantSnapshot(**fields), {str(source) for source in completed}

    def save(self, tenant_key: str, snapshot: "TenantSnapshot", completed_sources: set[str]) -> None:
        payload: dict[str, Any] = {
            "schema_version": CHECKPOINT_SCHEMA_VERSION,
            "tenant_key": tenant_key,
            "completed_sources": sorted(completed_sources),
            "snapshot": asdict(snapshot),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=f".{self.path.name}.", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            last_error: OSError | None = None
            for attempt in range(4):
                try:
                    Path(temp_name).replace(self.path)
                    last_error = None
                    break
                except PermissionError as exc:
                    last_error = exc
                    if attempt == 3:
                        break
                    time.sleep(0.25 * (2**attempt))
            if last_error is not None:
                raise last_error
        except Exception:
            Path(temp_name).unlink(missing_ok=True)
            raise

    def clear(self) -> bool:
        for attempt in range(6):
            try:
                self.path.unlink(missing_ok=True)
                return True
            except PermissionError as exc:
                if attempt == 5:
                    logger.warning(
                        "No se pudo eliminar el checkpoint %s porque continúa bloqueado: %s",
                        self.path,
                        exc,
                    )
                    return False
                time.sleep(0.25 * (2**attempt))
        return False
