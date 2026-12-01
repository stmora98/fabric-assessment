"""Read Fabric capacity events directly from an accessible Eventhouse."""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlparse

import requests

from . import auth
from .capacity_events import (
    OPERATION_EVENT,
    STATE_EVENT,
    SUMMARY_EVENT,
    SUPPORTED_EVENTS,
    aggregate_capacity_events,
)
from .collector import TenantSnapshot
from .fabric_api import FabricClient

logger = logging.getLogger("fabric_assessment.capacity_eventhouse")

KQL_ITEM_TYPES = {"eventhouse", "kqldatabase", "realtimedatabase"}
MAX_EVENT_ROWS = 100_000

CAPACITY_DATA_FIELDS = (
    "capacityId",
    "capacityName",
    "capacityFriendlyName",
    "capacitySku",
    "windowStartTime",
    "windowEndTime",
    "baseCapacityUnits",
    "capacityUnitMs",
    "utilizationInteractive",
    "utilizationBackground",
    "interactiveDelayThresholdPercentage",
    "interactiveRejectionThresholdPercentage",
    "backgroundRejectionThresholdPercentage",
    "overageAddCapacityUnitMs",
    "capacityState",
    "stateChangeReason",
    "transitionTime",
    "operationId",
    "operationName",
    "operationStartTime",
    "operationEndTime",
    "throttlingDelayMs",
    "status",
    "itemKind",
)


class EventhouseError(RuntimeError):
    pass


@dataclass(frozen=True)
class KqlDatabase:
    workspace_id: str
    workspace_name: str
    database_id: str
    database_name: str
    query_service_uri: str


class KustoRestClient:
    def __init__(
        self,
        access_token: str,
        *,
        timeout_seconds: int = 90,
        max_retries: int = 3,
    ) -> None:
        self.access_token = access_token
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries

    def execute(
        self,
        query_service_uri: str,
        database: str,
        csl: str,
        *,
        management: bool = False,
    ) -> list[dict[str, Any]]:
        parsed = urlparse(query_service_uri)
        if parsed.scheme.lower() != "https" or not parsed.netloc:
            raise EventhouseError(
                f"Eventhouse returned an invalid query service URI: {query_service_uri!r}"
            )
        endpoint = f"{query_service_uri.rstrip('/')}/v1/rest/{'mgmt' if management else 'query'}"
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        last_error: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                response = requests.post(
                    endpoint,
                    headers=headers,
                    json={"db": database, "csl": csl},
                    timeout=self.timeout_seconds,
                )
            except requests.RequestException as exc:
                last_error = exc
                if attempt == self.max_retries:
                    break
                time.sleep(min(2 ** (attempt - 1), 10))
                continue
            if response.status_code in {408, 429, 500, 502, 503, 504}:
                if attempt == self.max_retries:
                    raise EventhouseError(
                        f"Eventhouse query failed after {attempt} attempts "
                        f"(HTTP {response.status_code})."
                    )
                retry_after = response.headers.get("Retry-After")
                try:
                    delay = min(max(float(retry_after or 0), 0), 60)
                except ValueError:
                    delay = 0
                time.sleep(delay or min(2 ** (attempt - 1), 10))
                continue
            if response.status_code >= 400:
                detail = response.text.strip().replace("\n", " ")[:500]
                raise EventhouseError(
                    f"Eventhouse query returned HTTP {response.status_code}"
                    + (f": {detail}" if detail else ".")
                )
            try:
                payload = response.json()
            except ValueError as exc:
                raise EventhouseError("Eventhouse returned invalid JSON.") from exc
            return _primary_rows(payload)
        raise EventhouseError(
            f"Eventhouse query failed after {self.max_retries} attempts: {last_error}"
        )


def discover_kql_databases(
    snapshot: TenantSnapshot,
    fabric_client: FabricClient,
) -> tuple[list[KqlDatabase], list[str]]:
    databases: list[KqlDatabase] = []
    errors: list[str] = []
    seen: set[tuple[str, str]] = set()
    for workspace in snapshot.workspaces:
        items = workspace.get("items") or []
        has_kql_item = any(
            str(item.get("type") or "").casefold() in KQL_ITEM_TYPES for item in items
        )
        if not has_kql_item:
            continue
        workspace_id = str(workspace.get("id") or "")
        if not workspace_id:
            continue
        try:
            records = fabric_client.list_kql_databases(workspace_id)
        except Exception as exc:  # noqa: BLE001 - returned as explicit diagnostics
            errors.append(f"{workspace_id}: {exc}")
            continue
        for record in records:
            properties = record.get("properties") or {}
            database_id = str(record.get("id") or "")
            uri = str(properties.get("queryServiceUri") or "")
            if not database_id or not uri:
                continue
            key = (workspace_id.casefold(), database_id.casefold())
            if key in seen:
                continue
            seen.add(key)
            databases.append(
                KqlDatabase(
                    workspace_id=workspace_id,
                    workspace_name=str(
                        workspace.get("displayName") or workspace.get("name") or workspace_id
                    ),
                    database_id=database_id,
                    database_name=str(
                        record.get("displayName") or record.get("name") or database_id
                    ),
                    query_service_uri=uri,
                )
            )
    return databases, errors


def collect_eventhouse_capacity_events(
    snapshot: TenantSnapshot,
    fabric_client: FabricClient,
    auth_result: auth.AuthResult,
    *,
    lookback_days: int = 7,
    on_code: Callable[[str], None] | None = None,
) -> tuple[dict[str, dict], dict]:
    if lookback_days < 1 or lookback_days > 30:
        raise ValueError("Eventhouse lookback days must be between 1 and 30.")

    databases, discovery_errors = discover_kql_databases(snapshot, fabric_client)
    if not databases:
        status = {
            "status": "failed" if discovery_errors else "unavailable",
            "source": "eventhouse",
            "count": 0,
            "candidate_count": 0,
            "lookback_days": lookback_days,
            "message": "No se encontró una KQL Database accesible con eventos de capacidad.",
        }
        if discovery_errors:
            status["error"] = "; ".join(discovery_errors[:10])
        return {}, status

    token = auth.acquire_kusto_token(auth_result, on_code=on_code)
    kusto = KustoRestClient(token)
    viable: list[tuple[KqlDatabase, list[str], list[dict], dict[str, dict], dict]] = []
    query_errors: list[str] = []
    for database in databases:
        try:
            schema_rows = kusto.execute(
                database.query_service_uri,
                database.database_name,
                (
                    f".show database {_kusto_entity(database.database_name)} "
                    "schema as json"
                ),
                management=True,
            )
            table_schemas = _extract_table_schemas(schema_rows)
            supported_tables = [
                name for name, columns in table_schemas.items()
                if _supported_table_kind(columns) is not None
            ]
            if not supported_tables:
                continue
            events: list[dict] = []
            truncated = False
            for table_name in supported_tables:
                rows = kusto.execute(
                    database.query_service_uri,
                    database.database_name,
                    _event_query(
                        table_name,
                        table_schemas[table_name],
                        lookback_days=lookback_days,
                    ),
                )
                if len(rows) > MAX_EVENT_ROWS:
                    truncated = True
                    rows = rows[:MAX_EVENT_ROWS]
                events.extend(_rows_to_events(rows, table_schemas[table_name]))
            metrics, aggregate_status = aggregate_capacity_events(
                events,
                snapshot.capacities,
            )
            if metrics:
                viable.append(
                    (database, supported_tables, events, metrics, aggregate_status)
                )
                if truncated:
                    aggregate_status["truncated"] = True
        except Exception as exc:  # noqa: BLE001 - preserve other candidates
            query_errors.append(f"{database.workspace_name}/{database.database_name}: {exc}")

    if not viable:
        return {}, {
            "status": "failed" if query_errors else "unavailable",
            "source": "eventhouse",
            "count": 0,
            "candidate_count": len(databases),
            "lookback_days": lookback_days,
            "message": "No se encontraron eventos compatibles para las capacidades evaluadas.",
            **({"error": "; ".join(query_errors[:10])} if query_errors else {}),
        }

    viable.sort(
        key=lambda entry: (
            entry[4].get("capacity_count", 0),
            entry[4].get("count", 0),
        ),
        reverse=True,
    )
    best = viable[0]
    if len(viable) > 1:
        best_score = (best[4].get("capacity_count", 0), best[4].get("count", 0))
        second_score = (
            viable[1][4].get("capacity_count", 0),
            viable[1][4].get("count", 0),
        )
        if second_score == best_score:
            names = ", ".join(
                f"{entry[0].workspace_name}/{entry[0].database_name}"
                for entry in viable[:5]
            )
            raise EventhouseError(
                "Se encontraron varias KQL Databases equivalentes con eventos de "
                f"capacidad ({names}). Conserva una sola fuente o usa un archivo explícito."
            )

    database, tables, _events, metrics, aggregate_status = best
    status = {
        **aggregate_status,
        "status": "partial" if aggregate_status.get("truncated") else "success",
        "source": "eventhouse",
        "workspace_id": database.workspace_id,
        "workspace_name": database.workspace_name,
        "database_id": database.database_id,
        "database_name": database.database_name,
        "tables": tables,
        "candidate_count": len(databases),
        "lookback_days": lookback_days,
    }
    if discovery_errors or query_errors:
        status["diagnostics"] = (discovery_errors + query_errors)[:10]
    if aggregate_status.get("truncated"):
        status["message"] = (
            f"Se alcanzó el límite de {MAX_EVENT_ROWS} filas en al menos una tabla."
        )
    logger.info(
        "Capacity events loaded from Eventhouse %s/%s (%d event(s)).",
        database.workspace_name,
        database.database_name,
        status.get("count", 0),
    )
    return metrics, status


def _primary_rows(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        raise EventhouseError("Eventhouse returned an unexpected response shape.")
    tables = payload.get("Tables")
    if not isinstance(tables, list):
        error = payload.get("error") or payload.get("Error")
        raise EventhouseError(f"Eventhouse query failed: {error or 'missing Tables response'}")
    for table in tables:
        if str(table.get("TableName") or "").casefold() == "querystatus":
            status_rows = _table_rows(table)
            failures = [
                row for row in status_rows
                if _as_int(row.get("Severity")) is not None
                and _as_int(row.get("Severity")) <= 2
            ]
            if failures:
                detail = failures[0].get("StatusDescription") or failures[0]
                raise EventhouseError(f"Eventhouse reported a partial query failure: {detail}")
    primary = next(
        (
            table for table in tables
            if str(table.get("TableKind") or "").casefold() == "primaryresult"
        ),
        tables[0] if tables else None,
    )
    return _table_rows(primary) if primary else []


def _table_rows(table: dict) -> list[dict[str, Any]]:
    columns = [
        str(column.get("ColumnName") or column.get("Name") or "")
        for column in table.get("Columns", [])
    ]
    rows: list[dict[str, Any]] = []
    for row in table.get("Rows", []):
        if isinstance(row, dict):
            rows.append(row)
        elif isinstance(row, list):
            rows.append(dict(zip(columns, row)))
    return rows


def _extract_table_schemas(rows: list[dict[str, Any]]) -> dict[str, set[str]]:
    schemas: dict[str, set[str]] = {}
    for row in rows:
        for value in row.values():
            if not isinstance(value, str):
                continue
            try:
                document = json.loads(value)
            except json.JSONDecodeError:
                continue
            _walk_schema(document, schemas)
    return schemas


def _walk_schema(node: Any, schemas: dict[str, set[str]]) -> None:
    if isinstance(node, dict):
        tables = node.get("Tables")
        if isinstance(tables, dict):
            for table_name, table in tables.items():
                if not isinstance(table, dict):
                    continue
                columns = table.get("OrderedColumns") or table.get("Columns") or []
                names = {
                    str(column.get("Name") or column.get("ColumnName") or "")
                    for column in columns
                    if isinstance(column, dict)
                }
                if names:
                    schemas[str(table_name)] = names
        for value in node.values():
            _walk_schema(value, schemas)
    elif isinstance(node, list):
        for value in node:
            _walk_schema(value, schemas)


def _supported_table_kind(columns: set[str]) -> str | None:
    lowered = {column.casefold() for column in columns}
    if {"type", "data"}.issubset(lowered):
        return "cloud_event"
    if "capacityid" not in lowered:
        return None
    if {"operationid", "operationname", "throttlingdelayms"} & lowered:
        return "operation"
    if {"windowstarttime", "utilizationinteractive", "utilizationbackground"} & lowered:
        return "summary"
    if {"capacitystate", "statechangereason", "transitiontime"} & lowered:
        return "state"
    return None


def _event_query(
    table_name: str,
    columns: set[str],
    *,
    lookback_days: int,
) -> str:
    kind = _supported_table_kind(columns)
    if kind is None:
        raise EventhouseError(f"Unsupported Eventhouse table schema: {table_name}")
    inferred_type = {
        "summary": SUMMARY_EVENT,
        "state": STATE_EVENT,
        "operation": OPERATION_EVENT,
    }.get(kind, "")
    table_literal = json.dumps(table_name)
    if kind == "cloud_event":
        payload_extension = (
            '| extend _payload = todynamic(tostring(column_ifexists("data", "")))\n'
        )
        event_time_expression = f"""case(
    _event_type == {json.dumps(OPERATION_EVENT)}, coalesce(
        todatetime(_payload.operationStartTime),
        todatetime(column_ifexists("time", ""))
    ),
    _event_type == {json.dumps(SUMMARY_EVENT)}, coalesce(
        todatetime(_payload.windowStartTime),
        todatetime(column_ifexists("time", ""))
    ),
    _event_type == {json.dumps(STATE_EVENT)}, coalesce(
        todatetime(_payload.transitionTime),
        todatetime(column_ifexists("time", ""))
    ),
    todatetime(column_ifexists("time", ""))
)"""
        data_projection = "_payload"
    else:
        payload_extension = ""
        event_time_field = {
            "summary": "windowStartTime",
            "operation": "operationStartTime",
            "state": "transitionTime",
        }[kind]
        event_time_expression = f"""coalesce(
    todatetime(column_ifexists({json.dumps(event_time_field)}, "")),
    todatetime(column_ifexists("time", ""))
)"""
        data_projection = 'todynamic(tostring(column_ifexists("data", "")))'
    field_projections = ",\n    ".join(
        f"{_kusto_entity(field)}=column_ifexists({json.dumps(field)}, \"\")"
        for field in CAPACITY_DATA_FIELDS
    )
    return f"""table({table_literal})
{payload_extension}| extend _event_type = tostring(column_ifexists("type", {json.dumps(inferred_type)}))
| extend _event_time = {event_time_expression}
| where _event_time between (ago({lookback_days}d) .. now() + 5m)
| where _event_type in ({", ".join(json.dumps(value) for value in sorted(SUPPORTED_EVENTS))})
| top {MAX_EVENT_ROWS + 1} by _event_time desc
| project
    ['id']=tostring(column_ifexists("id", "")),
    ['source']=tostring(column_ifexists("source", "")),
    ['subject']=tostring(column_ifexists("subject", "")),
    ['type']=_event_type,
    ['time']=tostring(_event_time),
    ['data']={data_projection},
    {field_projections}"""


def _kusto_entity(name: str) -> str:
    return "['" + name.replace("'", "''") + "']"


def _rows_to_events(rows: list[dict[str, Any]], columns: set[str]) -> list[dict]:
    kind = _supported_table_kind(columns)
    inferred_type = {
        "summary": SUMMARY_EVENT,
        "state": STATE_EVENT,
        "operation": OPERATION_EVENT,
    }.get(kind or "", "")
    events: list[dict] = []
    for row in rows:
        nested_data = row.get("data")
        if isinstance(nested_data, str):
            try:
                nested_data = json.loads(nested_data)
            except json.JSONDecodeError:
                nested_data = None
        if isinstance(nested_data, dict):
            data = nested_data
        else:
            data = {
                field: row[field]
                for field in CAPACITY_DATA_FIELDS
                if row.get(field) not in (None, "")
            }
        event_type = str(row.get("type") or inferred_type)
        if event_type not in SUPPORTED_EVENTS or not data:
            continue
        events.append(
            {
                "id": row.get("id"),
                "source": row.get("source"),
                "subject": row.get("subject"),
                "type": event_type,
                "time": row.get("time"),
                "data": data,
            }
        )
    return events


def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
