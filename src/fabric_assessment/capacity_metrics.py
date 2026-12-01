"""Best-effort reads from the Microsoft Fabric Capacity Metrics semantic model.

Microsoft supports this semantic model only for the reports shipped with the
Capacity Metrics app. Direct reads are therefore experimental, never used for
scoring, and must fail without interrupting the assessment.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

import requests

from .collector import TenantSnapshot

logger = logging.getLogger("fabric_assessment.capacity_metrics")

EXECUTE_QUERIES_URL = (
    "https://api.powerbi.com/v1.0/myorg/groups/{workspace_id}/"
    "datasets/{dataset_id}/executeQueries"
)

CONNECTION_TEST_DAX = 'EVALUATE ROW("ok", 1)'

CU_TREND_DAX = """
EVALUATE
SUMMARIZECOLUMNS(
    'Capacities'[Capacity name],
    'Capacities'[Capacity Id],
    'Capacities'[SKU],
    'Capacities'[State],
    "Autoscale CU %", [Autoscale CU usage %],
    "Avg Util 24h", [Average utilization (last 24 hours)],
    "Affected Requests", [Affected requests]
)
ORDER BY 'Capacities'[Capacity name]
"""

EXPERIMENTAL_MESSAGE = (
    "Datos obtenidos directamente del semantic model de Microsoft Fabric Capacity "
    "Metrics como snapshot de las últimas 24 horas. Microsoft no soporta este modelo "
    "para consumo externo; los resultados son informativos y no afectan el Health Score."
)


@dataclass(frozen=True)
class CapacityMetricsModel:
    workspace_id: str
    workspace_name: str
    dataset_id: str
    dataset_name: str


@dataclass
class CapacityMetricsClient:
    access_token: str
    workspace_id: str
    dataset_id: str

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
        }

    def _execute(self, dax: str) -> list[dict]:
        url = EXECUTE_QUERIES_URL.format(
            workspace_id=self.workspace_id,
            dataset_id=self.dataset_id,
        )
        response = requests.post(
            url,
            headers=self._headers(),
            json={
                "queries": [{"query": dax}],
                "serializerSettings": {"includeNulls": True},
            },
            timeout=60,
        )
        if not response.ok:
            raise RuntimeError(
                "Capacity Metrics executeQueries returned "
                f"HTTP {response.status_code}; body: {response.text[:1000]}"
            )
        document = response.json()
        try:
            result = document["results"][0]
            if result.get("error"):
                raise RuntimeError(
                    f"Capacity Metrics DAX query failed: {result['error']}"
                )
            return result["tables"][0].get("rows", [])
        except (KeyError, IndexError, TypeError) as exc:
            raise ValueError(
                "Capacity Metrics returned an unexpected executeQueries response."
            ) from exc

    def probe_connection(self) -> None:
        self._execute(CONNECTION_TEST_DAX)

    def query_health(self) -> list[dict]:
        return self._execute(CU_TREND_DAX)


def discover_capacity_metrics_model(workspaces: list[dict]) -> CapacityMetricsModel | None:
    candidates: list[CapacityMetricsModel] = []
    for workspace in workspaces:
        if str(workspace.get("state", "")).casefold() == "deleted":
            continue
        if "capacity metrics" not in str(workspace.get("name", "")).casefold():
            continue
        workspace_id = workspace.get("id")
        if not workspace_id:
            continue
        for item in workspace.get("items", []):
            item_type = str(item.get("type", "")).casefold()
            item_name = str(item.get("displayName") or item.get("name") or "")
            if item_type not in {"semanticmodel", "dataset"}:
                continue
            if "capacity metrics" not in item_name.casefold():
                continue
            if item.get("id"):
                candidates.append(
                    CapacityMetricsModel(
                        workspace_id=str(workspace_id),
                        workspace_name=str(workspace.get("name") or workspace_id),
                        dataset_id=str(item["id"]),
                        dataset_name=item_name,
                    )
                )
    if not candidates:
        return None
    candidates.sort(
        key=lambda model: (
            model.workspace_name.casefold() != "microsoft fabric capacity metrics",
            model.dataset_name.casefold() != "fabric capacity metrics",
            model.workspace_id,
            model.dataset_id,
        )
    )
    return candidates[0]


def collect_experimental_capacity_metrics(
    snapshot: TenantSnapshot,
    access_token: str,
) -> dict:
    model = discover_capacity_metrics_model(snapshot.workspaces)
    if model is None:
        return {
            "status": "not_available",
            "count": 0,
            "message": "No se encontró un semantic model activo de Fabric Capacity Metrics.",
            "experimental": True,
        }

    client = CapacityMetricsClient(
        access_token=access_token,
        workspace_id=model.workspace_id,
        dataset_id=model.dataset_id,
    )
    try:
        client.probe_connection()
        rows = client.query_health()
        normalized_rows = [_normalize_row(row) for row in rows]
    except (RuntimeError, ValueError, requests.RequestException) as exc:
        logger.warning("Experimental Capacity Metrics query unavailable: %s", exc)
        return {
            "status": "unavailable",
            "count": 0,
            "message": str(exc),
            "experimental": True,
            "workspace_id": model.workspace_id,
            "dataset_id": model.dataset_id,
        }

    matched = 0
    for capacity in snapshot.capacities:
        capacity_id = str(capacity.get("id") or "").casefold()
        capacity_name = str(capacity.get("displayName") or "").casefold()
        capacity_rows = [
            row
            for row in normalized_rows
            if (
                row.get("capacityId")
                and str(row["capacityId"]).casefold() == capacity_id
            )
            or (
                row.get("capacityName")
                and str(row["capacityName"]).casefold() == capacity_name
            )
        ]
        if capacity_rows:
            capacity["capacity_metrics_experimental"] = {
                "rows": capacity_rows,
                "workspace_id": model.workspace_id,
                "dataset_id": model.dataset_id,
                "supported": False,
            }
            matched += len(capacity_rows)

    status = "experimental" if matched else "experimental_empty"
    message = EXPERIMENTAL_MESSAGE
    if normalized_rows and not matched:
        message += " La consulta devolvió capacidades que no coincidieron con el inventario."
    elif not normalized_rows:
        message += " La consulta no devolvió filas."
    return {
        "status": status,
        "count": matched,
        "message": message,
        "experimental": True,
        "workspace_id": model.workspace_id,
        "dataset_id": model.dataset_id,
        "rows_returned": len(normalized_rows),
    }


def _normalize_row(row: dict) -> dict:
    return {
        "capacityName": _row_value(row, "Capacity name"),
        "capacityId": _row_value(row, "Capacity Id"),
        "sku": _row_value(row, "SKU"),
        "state": _row_value(row, "State"),
        "autoscaleCuPct": _percentage(_row_value(row, "Autoscale CU %")),
        "averageUtilization24hPct": _percentage(_row_value(row, "Avg Util 24h")),
        "affectedRequests": _number(_row_value(row, "Affected Requests")),
    }


def _row_value(row: dict, expected_name: str):
    expected = expected_name.casefold()
    for key, value in row.items():
        normalized_key = str(key).casefold()
        if normalized_key in {expected, f"[{expected}]"} or normalized_key.endswith(
            f"[{expected}]"
        ):
            return value
    return None


def _number(value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip().rstrip("%")
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _percentage(value: object) -> float | None:
    number = _number(value)
    if number is None:
        return None
    return round(number * 100 if -1 <= number <= 1 else number, 4)
