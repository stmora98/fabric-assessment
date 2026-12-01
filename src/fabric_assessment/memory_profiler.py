"""Memory profiling and optimization for large snapshot datasets."""

import tracemalloc
from dataclasses import dataclass, field
from typing import Dict, List, Optional
import psutil
import os


@dataclass
class MemorySnapshot:
    """Point-in-time memory measurement."""
    timestamp: float
    rss_mb: float  # Resident Set Size
    vms_mb: float  # Virtual Memory Size
    percent: float  # % of system memory


@dataclass
class MemoryOperation:
    """Memory usage tracking for a specific operation."""
    name: str
    start_rss_mb: float
    peak_rss_mb: float
    end_rss_mb: float
    items_processed: int = 0
    duration_seconds: float = 0.0
    
    @property
    def delta_mb(self) -> float:
        """Memory delta from start to end."""
        return self.end_rss_mb - self.start_rss_mb
    
    @property
    def per_item_mb(self) -> float:
        """Memory per item processed."""
        if self.items_processed == 0:
            return 0.0
        return self.delta_mb / self.items_processed


class MemoryProfiler:
    """Track memory usage and provide optimization hints."""
    
    def __init__(self):
        self.process = psutil.Process(os.getpid())
        self.operations: List[MemoryOperation] = []
        self.threshold_mb = 500  # Alert threshold
        self._tracing_enabled = False
    
    def start_trace(self):
        """Begin memory tracing."""
        tracemalloc.start()
        self._tracing_enabled = True
    
    def stop_trace(self) -> Dict[str, int]:
        """Stop tracing and get top allocations."""
        if not self._tracing_enabled:
            return {}
        
        current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        self._tracing_enabled = False
        
        return {
            'current_mb': round(current / 1024 / 1024, 2),
            'peak_mb': round(peak / 1024 / 1024, 2),
        }
    
    def get_current_memory(self) -> MemorySnapshot:
        """Get current process memory usage."""
        mem_info = self.process.memory_info()
        memory_percent = self.process.memory_percent()
        
        return MemorySnapshot(
            timestamp=os.times()[4],
            rss_mb=mem_info.rss / 1024 / 1024,
            vms_mb=mem_info.vms / 1024 / 1024,
            percent=memory_percent
        )
    
    def record_operation(self, operation: MemoryOperation):
        """Record a completed operation's memory usage."""
        self.operations.append(operation)
    
    def get_optimization_hints(self) -> List[str]:
        """Analyze memory usage and provide optimization suggestions."""
        hints = []
        
        if not self.operations:
            return hints
        
        # High memory operations
        high_mem_ops = [op for op in self.operations 
                       if op.delta_mb > 100]
        if high_mem_ops:
            top_op = max(high_mem_ops, key=lambda x: x.delta_mb)
            hints.append(
                f"High memory operation: {top_op.name} consumed {top_op.delta_mb:.1f}MB. "
                f"Consider batching or streaming."
            )
        
        # Operations with high per-item cost
        expensive_ops = [op for op in self.operations 
                        if op.items_processed > 100 and op.per_item_mb > 0.5]
        if expensive_ops:
            top_op = max(expensive_ops, key=lambda x: x.per_item_mb)
            hints.append(
                f"High per-item memory: {top_op.name} uses {top_op.per_item_mb:.3f}MB per item. "
                f"Possible data structure optimization."
            )
        
        # Slow operations with large payloads
        slow_ops = [op for op in self.operations 
                   if op.duration_seconds > 5 and op.delta_mb > 50]
        if slow_ops:
            top_op = max(slow_ops, key=lambda x: x.duration_seconds)
            hints.append(
                f"Slow high-memory operation: {top_op.name} took {top_op.duration_seconds:.1f}s. "
                f"Check API pagination and consider concurrent collection."
            )
        
        # Total memory trend
        current = self.get_current_memory()
        if current.rss_mb > self.threshold_mb:
            hints.append(
                f"Peak memory usage {current.rss_mb:.0f}MB exceeds threshold {self.threshold_mb}MB. "
                f"Process {current.percent:.1f}% of system memory."
            )
        
        return hints
    
    def get_summary(self) -> Dict:
        """Get memory profiling summary."""
        if not self.operations:
            return {'message': 'No operations recorded'}
        
        total_delta = sum(op.delta_mb for op in self.operations)
        avg_duration = sum(op.duration_seconds for op in self.operations) / len(self.operations)
        total_items = sum(op.items_processed for op in self.operations)
        
        return {
            'total_operations': len(self.operations),
            'total_memory_delta_mb': round(total_delta, 2),
            'peak_operation': max(self.operations, key=lambda x: x.delta_mb).name 
                             if self.operations else None,
            'average_operation_duration_s': round(avg_duration, 2),
            'total_items_processed': total_items,
            'average_per_item_kb': round(
                (total_delta * 1024 / total_items) if total_items > 0 else 0, 2
            ),
            'optimization_hints': self.get_optimization_hints(),
        }


class MemoryOptimizedCollector:
    """Wrapper for memory-efficient data collection via batching."""
    
    def __init__(self, batch_size: int = 100, profiler: Optional[MemoryProfiler] = None):
        self.batch_size = batch_size
        self.profiler = profiler or MemoryProfiler()
    
    async def collect_large_dataset(self, 
                                    fetch_page_fn,
                                    continuation_fn,
                                    total_expected: int = None) -> List[Dict]:
        """Collect data in batches to minimize peak memory."""
        all_items = []
        page_count = 0
        
        async for page_items, continuation in fetch_page_fn():
            all_items.extend(page_items)
            page_count += 1
            
            # Optional: yield periodically to reduce memory
            if len(all_items) >= self.batch_size:
                yield all_items[:self.batch_size]
                all_items = all_items[self.batch_size:]
            
            if not continuation:
                break
        
        # Yield remaining
        if all_items:
            yield all_items
