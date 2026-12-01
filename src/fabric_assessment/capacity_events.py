"""Load supported Fabric capacity events exported from a customer Eventstream."""
from __future__ import annotations

import json
import logging
from collections import defaultdict
from pathlib import Path

logger = logging.getLogger("fabric_assessment.capacity_events")

SUMMARY_EVENT = "Microsoft.Fabric.Capacity.Summary"
STATE_EVENT = "Microsoft.Fabric.Capacity.State"
OPERATION_EVENT = "Microsoft.Fabric.CapacityOperationEvents.Operation"
SUPPORTED_EVENTS = {SUMMARY_EVENT, STATE_EVENT, OPERATION_EVENT}


def _read_events(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8-sig")
    try:
        document = json.loads(text)
    except json.JSONDecodeError:
        events = []
        for line_number, line in enumerate(text.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON on line {line_number}: {exc.msg}") from exc
            if not isinstance(event, dict):
                raise ValueError(f"Expected a JSON object on line {line_number}.")
            events.append(event)
        return events

    if isinstance(document, list):
        events = document
    elif isinstance(document, dict) and isinstance(document.get("events"), list):
        events = document["events"]
    elif isinstance(document, dict):
        events = [document]
    else:
        raise ValueError("Expected a CloudEvent object, an array, or an object with an events array.")

    if not all(isinstance(event, dict) for event in events):
        raise ValueError("Every capacity event must be a JSON object.")
    return events


def _capacity_id(event: dict, data: dict) -> str | None:
    value = data.get("capacityId")
    if value:
        return str(value)
    subject = str(event.get("subject") or "")
    parts = subject.strip("/").split("/")
    if len(parts) >= 2 and parts[0].lower() == "capacities":
        return parts[1]
    return None


def _number(value: object) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _max_number(values: list[float | None]) -> float | None:
    numbers = [value for value in values if value is not None]
    return max(numbers) if numbers else None


def load_capacity_events(path: Path, capacities: list[dict]) -> tuple[dict[str, dict], dict]:
    """Aggregate overview/operation events by capacity without retaining item or user data."""
    return aggregate_capacity_events(_read_events(path), capacities)


def aggregate_capacity_events(
    events: list[dict],
    capacities: list[dict],
) -> tuple[dict[str, dict], dict]:
    """Aggregate in-memory CloudEvents without retaining item or user data."""
    if not all(isinstance(event, dict) for event in events):
        raise ValueError("Every capacity event must be a JSON object.")
    by_id = {str(cap.get("id", "")).casefold(): cap for cap in capacities if cap.get("id")}
    by_name = {
        str(cap.get("displayName") or cap.get("name") or "").casefold(): cap
        for cap in capacities
        if cap.get("displayName") or cap.get("name")
    }
    aggregates: dict[str, dict] = defaultdict(
        lambda: {
            "cu_trend": [],
            "summary_event_count": 0,
            "state_event_count": 0,
            "overload_event_count": 0,
            "operation_count": 0,
            "throttled_operation_count": 0,
            "failed_operation_count": 0,
            "total_operation_cu_seconds": 0.0,
            "workload_summary": {},
            "event_start": None,
            "event_end": None,
            "_summary_windows": set(),
            "_operation_ids": set(),
        }
    )
    ignored = 0
    duplicates = 0

    for event in events:
        event_type = event.get("type")
        data = event.get("data")
        if event_type not in SUPPORTED_EVENTS or not isinstance(data, dict):
            ignored += 1
            continue

        cap_id = _capacity_id(event, data)
        capacity = by_id.get(str(cap_id or "").casefold())
        if capacity is None:
            cap_name = str(data.get("capacityName") or data.get("capacityFriendlyName") or "")
            capacity = by_name.get(cap_name.casefold())
        if capacity is None:
            ignored += 1
            continue

        cap_key = str(capacity.get("id") or cap_id)
        aggregate = aggregates[cap_key]
        if event_type == SUMMARY_EVENT:
            event_time = data.get("windowStartTime") or event.get("time")
            event_end = data.get("windowEndTime") or event_time
        elif event_type == STATE_EVENT:
            event_time = data.get("transitionTime") or event.get("time")
            event_end = event_time
        else:
            event_time = data.get("operationStartTime") or event.get("time")
            event_end = data.get("operationEndTime") or event_time
        if event_time:
            aggregate["event_start"] = min(aggregate["event_start"], event_time) if aggregate["event_start"] else event_time
            aggregate["event_end"] = max(aggregate["event_end"], event_end) if aggregate["event_end"] else event_end

        if event_type == SUMMARY_EVENT:
            window_start = str(data.get("windowStartTime") or event.get("time") or "")
            if not window_start:
                ignored += 1
                continue
            window_key = (cap_key, window_start, str(data.get("windowEndTime") or ""))
            if window_key in aggregate["_summary_windows"]:
                duplicates += 1
                continue
            aggregate["_summary_windows"].add(window_key)
            aggregate["summary_event_count"] += 1

            base_cus = _number(data.get("baseCapacityUnits"))
            capacity_unit_ms = _number(data.get("capacityUnitMs"))
            interactive_ms = _number(data.get("utilizationInteractive"))
            background_ms = _number(data.get("utilizationBackground"))
            sku = str(data.get("capacitySku") or capacity.get("sku") or "")
            budget_ms = base_cus * 1000 * 30 if base_cus and base_cus > 0 else None
            is_p_sku = sku.upper().startswith("P")
            interactive_pct = interactive_ms / budget_ms * 100 if interactive_ms is not None and budget_ms and not is_p_sku else None
            background_pct = background_ms / budget_ms * 100 if background_ms is not None and budget_ms and not is_p_sku else None
            total_pct = capacity_unit_ms / budget_ms * 100 if capacity_unit_ms is not None and budget_ms and not is_p_sku else None
            threshold_values = [
                _number(data.get("interactiveDelayThresholdPercentage")),
                _number(data.get("interactiveRejectionThresholdPercentage")),
                _number(data.get("backgroundRejectionThresholdPercentage")),
            ]
            delay_pct = threshold_values[0]
            rejection_pct = threshold_values[1]
            background_rejection_pct = threshold_values[2]
            recovery_candidates = [
                (delay_pct - 100) * 10 if delay_pct is not None and delay_pct > 100 else None,
                (rejection_pct - 100) * 60 if rejection_pct is not None and rejection_pct > 100 else None,
                (background_rejection_pct - 100) * 1440
                if background_rejection_pct is not None and background_rejection_pct > 100
                else None,
            ]
            aggregate["cu_trend"].append(
                {
                    "timePoint": window_start,
                    "interactivePct": interactive_pct,
                    "backgroundPct": background_pct,
                    "totalPct": total_pct,
                    "throttled": any(value is not None and value > 100 for value in threshold_values),
                    "interactiveDelayPct": delay_pct,
                    "interactiveRejectionPct": rejection_pct,
                    "backgroundRejectionPct": background_rejection_pct,
                    "estimatedRecoveryMinutes": _max_number(recovery_candidates),
                    "overageCapacityUnitMs": _number(data.get("overageAddCapacityUnitMs")),
                    "capacitySku": sku or None,
                }
            )
        elif event_type == STATE_EVENT:
            aggregate["state_event_count"] += 1
            state = str(data.get("capacityState") or "").casefold()
            reason = str(data.get("stateChangeReason") or "").casefold()
            if "overload" in state or reason in {"interactivedelay", "interactiverejection", "backgroundrejection"}:
                aggregate["overload_event_count"] += 1
        else:
            operation_id = str(event.get("id") or data.get("operationId") or "")
            if operation_id and operation_id in aggregate["_operation_ids"]:
                duplicates += 1
                continue
            if operation_id:
                aggregate["_operation_ids"].add(operation_id)
            aggregate["operation_count"] += 1
            delay = _number(data.get("throttlingDelayMs")) or 0
            if delay > 0:
                aggregate["throttled_operation_count"] += 1
            if str(data.get("status") or "").casefold() in {"failed", "failure"}:
                aggregate["failed_operation_count"] += 1
            cu_ms = _number(data.get("capacityUnitMs"))
            if cu_ms is not None:
                aggregate["total_operation_cu_seconds"] += cu_ms / 1000
            workload = str(data.get("operationName") or data.get("itemKind") or "Unknown")
            workload_metrics = aggregate["workload_summary"].setdefault(
                workload,
                {"operation_count": 0, "throttled_operation_count": 0, "failed_operation_count": 0, "cu_seconds": 0.0},
            )
            workload_metrics["operation_count"] += 1
            workload_metrics["throttled_operation_count"] += int(delay > 0)
            workload_metrics["failed_operation_count"] += int(
                str(data.get("status") or "").casefold() in {"failed", "failure"}
            )
            workload_metrics["cu_seconds"] += (cu_ms or 0) / 1000

    output: dict[str, dict] = {}
    for cap_id, aggregate in aggregates.items():
        aggregate["cu_trend"].sort(key=lambda row: row["timePoint"] or "")
        daily: dict[str, list[dict]] = defaultdict(list)
        for point in aggregate["cu_trend"]:
            daily[str(point["timePoint"] or "unknown")[:10]].append(point)
        aggregate["cu_trend"] = [
            {
                "timePoint": day,
                "interactivePct": (
                    sum(point["interactivePct"] for point in points if point["interactivePct"] is not None)
                    / sum(1 for point in points if point["interactivePct"] is not None)
                    if any(point["interactivePct"] is not None for point in points) else None
                ),
                "backgroundPct": (
                    sum(point["backgroundPct"] for point in points if point["backgroundPct"] is not None)
                    / sum(1 for point in points if point["backgroundPct"] is not None)
                    if any(point["backgroundPct"] is not None for point in points) else None
                ),
                "totalPct": (
                    sum(point["totalPct"] for point in points if point["totalPct"] is not None)
                    / sum(1 for point in points if point["totalPct"] is not None)
                    if any(point["totalPct"] is not None for point in points) else None
                ),
                "throttled": any(point["throttled"] for point in points),
                "interactiveDelayPct": _max_number(
                    [point.get("interactiveDelayPct") for point in points]
                ),
                "interactiveRejectionPct": _max_number(
                    [point.get("interactiveRejectionPct") for point in points]
                ),
                "backgroundRejectionPct": _max_number(
                    [point.get("backgroundRejectionPct") for point in points]
                ),
                "estimatedRecoveryMinutes": _max_number(
                    [point.get("estimatedRecoveryMinutes") for point in points]
                ),
                "windows": len(points),
            }
            for day, points in sorted(daily.items())
        ]
        aggregate["total_operation_cu_seconds"] = round(aggregate["total_operation_cu_seconds"], 3)
        for workload_metrics in aggregate["workload_summary"].values():
            workload_metrics["cu_seconds"] = round(workload_metrics["cu_seconds"], 3)
        aggregate.pop("_summary_windows")
        aggregate.pop("_operation_ids")
        output[cap_id] = dict(aggregate)

    metadata = {
        "status": "success" if output else "unavailable",
        "count": len(events) - ignored,
        "ignored_count": ignored,
        "duplicate_count": duplicates,
        "capacity_count": len(output),
    }
    if not output and events:
        metadata["error"] = "No supported capacity events matched the capacities in this assessment."
    logger.info(
        "Loaded capacity events: %d matched event(s), %d ignored, %d duplicate(s).",
        metadata["count"], ignored, duplicates,
    )
    return output, metadata