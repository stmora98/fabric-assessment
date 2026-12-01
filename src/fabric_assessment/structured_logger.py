"""Structured JSON logging with contextual fields for observability."""

import json
import logging
import time
from dataclasses import dataclass, asdict
from datetime import datetime
from typing import Any, Dict, Optional


@dataclass
class LogContext:
    """Contextual fields for all log events."""
    tenant_id: Optional[str] = None
    operation: Optional[str] = None
    workspace: Optional[str] = None
    duration_ms: float = 0.0
    
    def merge(self, **kwargs) -> 'LogContext':
        """Return new context with overrides."""
        current = asdict(self)
        current.update({k: v for k, v in kwargs.items() if v is not None})
        return LogContext(**current)


class StructuredLogger:
    """JSON logger with contextual fields for structured observability."""
    
    def __init__(self, name: str, context: Optional[LogContext] = None):
        self.logger = logging.getLogger(name)
        self.context = context or LogContext()
        self._start_time: Optional[float] = None
    
    def _format_event(self, level: str, message: str, **kwargs) -> str:
        """Format log event as JSON with context and custom fields."""
        event = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "level": level,
            "message": message,
            "logger": self.logger.name,
        }
        
        # Add context fields
        if self.context.tenant_id:
            event["tenant_id"] = self.context.tenant_id
        if self.context.operation:
            event["operation"] = self.context.operation
        if self.context.workspace:
            event["workspace"] = self.context.workspace
        
        # Add custom fields
        event.update(kwargs)
        
        return json.dumps(event, default=str)
    
    def info(self, message: str, **kwargs):
        """Log info with context."""
        self.logger.info(self._format_event("INFO", message, **kwargs))
    
    def warning(self, message: str, **kwargs):
        """Log warning with context."""
        self.logger.warning(self._format_event("WARNING", message, **kwargs))
    
    def error(self, message: str, exc_info: bool = False, **kwargs):
        """Log error with context."""
        self.logger.error(self._format_event("ERROR", message, **kwargs), 
                          exc_info=exc_info)
    
    def debug(self, message: str, **kwargs):
        """Log debug with context."""
        self.logger.debug(self._format_event("DEBUG", message, **kwargs))
    
    def start_timer(self):
        """Start timing an operation."""
        self._start_time = time.time()
    
    def end_timer(self, message: str, **kwargs) -> float:
        """End timing and log with duration."""
        if self._start_time is None:
            return 0.0
        
        duration_ms = (time.time() - self._start_time) * 1000
        self._start_time = None
        self.info(message, duration_ms=round(duration_ms, 2), **kwargs)
        return duration_ms
    
    def with_context(self, **kwargs) -> 'StructuredLogger':
        """Create child logger with merged context."""
        new_logger = StructuredLogger(self.logger.name, 
                                      self.context.merge(**kwargs))
        return new_logger


def setup_structured_logging(name: str, level: int = logging.INFO) -> StructuredLogger:
    """Initialize structured logging with JSON output."""
    logger = logging.getLogger(name)
    logger.setLevel(level)
    
    # Console handler with JSON format (no additional formatting)
    handler = logging.StreamHandler()
    handler.setLevel(level)
    handler.setFormatter(logging.Formatter('%(message)s'))
    
    # Remove existing handlers to avoid duplicates
    logger.handlers.clear()
    logger.addHandler(handler)
    logger.propagate = False
    
    return StructuredLogger(name)
