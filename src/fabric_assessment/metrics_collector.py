"""Performance metrics collection and export."""

from dataclasses import dataclass, field
from typing import Dict, List, Optional
from enum import Enum
import time


class MetricType(Enum):
    """Types of metrics collected."""
    COUNTER = "counter"      # Monotonically increasing count
    GAUGE = "gauge"          # Point-in-time value
    HISTOGRAM = "histogram"  # Distribution (latency, sizes)


@dataclass
class Metric:
    """Single metric value with metadata."""
    name: str
    value: float
    metric_type: MetricType
    labels: Dict[str, str] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)
    
    def __hash__(self):
        """Metrics are hashable by name and labels."""
        label_str = ",".join(f"{k}={v}" for k, v in sorted(self.labels.items()))
        return hash(f"{self.name}:{label_str}")


@dataclass
class MetricsSnapshot:
    """Point-in-time snapshot of all collected metrics."""
    timestamp: float
    metrics: List[Metric]
    
    def to_prometheus(self) -> str:
        """Export metrics in Prometheus text format."""
        lines = []
        
        # Group by metric name
        by_name: Dict[str, List[Metric]] = {}
        for metric in self.metrics:
            if metric.name not in by_name:
                by_name[metric.name] = []
            by_name[metric.name].append(metric)
        
        # Emit each metric with labels
        for name in sorted(by_name.keys()):
            lines.append(f"# HELP {name} Collected metric")
            lines.append(f"# TYPE {name} {by_name[name][0].metric_type.value}")
            
            for metric in by_name[name]:
                if metric.labels:
                    label_str = ",".join(f'{k}="{v}"' 
                                         for k, v in sorted(metric.labels.items()))
                    lines.append(f"{name}{{{label_str}}} {metric.value}")
                else:
                    lines.append(f"{name} {metric.value}")
        
        return "\n".join(lines)


class MetricsCollector:
    """Central collector for performance metrics."""
    
    def __init__(self):
        self.metrics: Dict[str, Metric] = {}
        self.start_time = time.time()
    
    def increment(self, name: str, value: float = 1.0, **labels):
        """Increment a counter metric."""
        key = self._metric_key(name, labels)
        if key not in self.metrics:
            self.metrics[key] = Metric(name, 0.0, MetricType.COUNTER, 
                                       labels=labels)
        self.metrics[key].value += value
        self.metrics[key].timestamp = time.time()
    
    def record_gauge(self, name: str, value: float, **labels):
        """Record a gauge (point-in-time value)."""
        key = self._metric_key(name, labels)
        self.metrics[key] = Metric(name, value, MetricType.GAUGE, 
                                   labels=labels)
    
    def record_histogram(self, name: str, value: float, **labels):
        """Record a histogram value (e.g., latency)."""
        key = self._metric_key(name, labels)
        if key not in self.metrics:
            self.metrics[key] = Metric(name, 0.0, MetricType.HISTOGRAM, 
                                       labels=labels)
        # For simplicity, store max value (can be extended to track distribution)
        self.metrics[key].value = max(self.metrics[key].value, value)
        self.metrics[key].timestamp = time.time()
    
    def snapshot(self) -> MetricsSnapshot:
        """Get current snapshot of all metrics."""
        return MetricsSnapshot(
            timestamp=time.time(),
            metrics=list(self.metrics.values())
        )
    
    def _metric_key(self, name: str, labels: Dict[str, str]) -> str:
        """Generate unique key for metric name + labels."""
        label_str = ",".join(f"{k}={v}" for k, v in sorted(labels.items()))
        return f"{name}:{label_str}" if label_str else name
    
    def reset(self):
        """Clear all collected metrics."""
        self.metrics.clear()


# Global metrics instance
_global_metrics = MetricsCollector()


def get_metrics() -> MetricsCollector:
    """Get global metrics collector instance."""
    return _global_metrics


class OperationTimer:
    """Context manager for timing operations and recording metrics."""
    
    def __init__(self, name: str, metrics: Optional[MetricsCollector] = None, **labels):
        self.name = name
        self.metrics = metrics or get_metrics()
        self.labels = labels
        self.start_time: Optional[float] = None
    
    def __enter__(self):
        self.start_time = time.time()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.start_time:
            duration_ms = (time.time() - self.start_time) * 1000
            self.metrics.record_histogram(f"{self.name}_latency_ms", 
                                         duration_ms, **self.labels)
        
        if exc_type is not None:
            self.metrics.increment(f"{self.name}_errors", 
                                   error_type=exc_type.__name__, **self.labels)
