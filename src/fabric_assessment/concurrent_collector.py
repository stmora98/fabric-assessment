"""Concurrent source collection with resource pooling and metrics."""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any, Callable

logger = logging.getLogger("fabric_assessment.concurrent_collector")


@dataclass
class CollectionMetrics:
    """Performance metrics for a single collection task."""

    source_name: str
    start_time: float = field(default_factory=time.time)
    end_time: float | None = None
    duration_seconds: float = 0.0
    item_count: int = 0
    data: Any = field(default=None, repr=False)
    status: str = "pending"  # pending | running | success | failed | skipped
    error: str | None = None

    def mark_running(self) -> None:
        self.status = "running"

    def mark_complete(self, item_count: int, error: str | None = None) -> None:
        self.end_time = time.time()
        self.duration_seconds = self.end_time - self.start_time
        self.item_count = item_count
        if error:
            self.status = "failed"
            self.error = error
        else:
            self.status = "success"

    def mark_skipped(self) -> None:
        self.end_time = time.time()
        self.duration_seconds = self.end_time - self.start_time
        self.status = "skipped"


@dataclass
class ConcurrentCollectionResult:
    """Aggregated results from concurrent collection."""

    all_metrics: list[CollectionMetrics] = field(default_factory=list)
    total_duration_seconds: float = 0.0
    completed_count: int = 0
    failed_count: int = 0
    skipped_count: int = 0

    def summary(self) -> dict[str, Any]:
        return {
            "total_duration_seconds": self.total_duration_seconds,
            "completed": self.completed_count,
            "failed": self.failed_count,
            "skipped": self.skipped_count,
            "total": len(self.all_metrics),
            "metrics_per_source": [
                {
                    "source": m.source_name,
                    "status": m.status,
                    "duration_seconds": m.duration_seconds,
                    "item_count": m.item_count,
                    "error": m.error,
                }
                for m in self.all_metrics
            ],
        }


class ConcurrentCollector:
    """Manages concurrent collection of multiple sources with pooling."""

    def __init__(self, max_workers: int = 4) -> None:
        self.max_workers = max(1, min(max_workers, 8))  # Clamp 1-8
        self.metrics: list[CollectionMetrics] = []

    def collect_all(
        self,
        tasks: dict[str, Callable[[], Any]],
        completed_sources: set[str] | None = None,
    ) -> ConcurrentCollectionResult:
        """
        Run all collection tasks concurrently.

        Args:
            tasks: {source_name: callable_that_returns_data}
            completed_sources: Sources to skip (already collected or persisted).

        Returns:
            ConcurrentCollectionResult with metrics and aggregates.
        """
        completed_sources = completed_sources or set()
        result = ConcurrentCollectionResult()
        start_time = time.time()

        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            future_map = {}
            for source_name, task in tasks.items():
                if source_name in completed_sources:
                    metric = CollectionMetrics(source_name)
                    metric.mark_skipped()
                    result.all_metrics.append(metric)
                    result.skipped_count += 1
                    logger.debug("Skipping %s (already completed).", source_name)
                    continue

                metric = CollectionMetrics(source_name)
                metric.mark_running()
                result.all_metrics.append(metric)
                future = executor.submit(self._run_task, source_name, task, metric)
                future_map[future] = metric

            for future in as_completed(future_map):
                metric = future_map[future]
                try:
                    future.result()
                    if metric.status == "success":
                        result.completed_count += 1
                    elif metric.status == "failed":
                        result.failed_count += 1
                except Exception as exc:
                    metric.mark_complete(0, str(exc))
                    result.failed_count += 1

        result.total_duration_seconds = time.time() - start_time
        self.metrics = result.all_metrics
        return result

    def _run_task(self, source_name: str, task: Callable[[], Any], metric: CollectionMetrics) -> None:
        """Execute a single collection task and update its metric."""
        try:
            logger.debug("Starting collection: %s", source_name)
            data = task()
            metric.data = data
            count = len(data) if isinstance(data, (list, dict)) else (1 if data else 0)
            metric.mark_complete(count)
            logger.debug("Completed %s in %.2fs (%d items).", source_name, metric.duration_seconds, count)
        except Exception as exc:
            metric.mark_complete(0, str(exc))
            logger.warning("Failed to collect %s: %s", source_name, exc)
