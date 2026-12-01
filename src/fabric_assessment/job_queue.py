"""Async job queue for multi-tenant assessment execution."""

import asyncio
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, Optional, List, Callable, Any
from datetime import datetime
import json


class JobStatus(Enum):
    """Job execution status."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class JobRequest:
    """Request to execute an assessment."""
    tenant_id: str
    client_id: str
    output_dir: str
    concurrent_workers: int = 4
    resume: bool = False
    checkpoint_path: Optional[str] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Serialize to dictionary."""
        return {
            'tenant_id': self.tenant_id,
            'client_id': self.client_id,
            'output_dir': self.output_dir,
            'concurrent_workers': self.concurrent_workers,
            'resume': self.resume,
            'checkpoint_path': self.checkpoint_path,
        }


@dataclass
class JobResult:
    """Result of a completed job."""
    job_id: str
    status: JobStatus
    tenant_id: str
    started_at: datetime
    completed_at: Optional[datetime] = None
    result_data: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Serialize to dictionary."""
        return {
            'job_id': self.job_id,
            'status': self.status.value,
            'tenant_id': self.tenant_id,
            'started_at': self.started_at.isoformat(),
            'completed_at': self.completed_at.isoformat() if self.completed_at else None,
            'result_data': self.result_data,
            'error': self.error,
        }


class AsyncJobQueue:
    """Queue for async assessment jobs with multi-tenant support."""
    
    def __init__(self, max_concurrent_jobs: int = 4, max_retries: int = 2):
        self.max_concurrent_jobs = max_concurrent_jobs
        self.max_retries = max_retries
        self.jobs: Dict[str, JobResult] = {}
        self.pending_requests: asyncio.Queue = asyncio.Queue()
        self.job_handlers: Dict[str, Callable] = {}
        self._running_tasks: Dict[str, asyncio.Task] = {}
        self._lock = asyncio.Lock()
    
    async def submit(self, request: JobRequest) -> str:
        """Submit a job and return job ID."""
        job_id = str(uuid.uuid4())
        
        result = JobResult(
            job_id=job_id,
            status=JobStatus.PENDING,
            tenant_id=request.tenant_id,
            started_at=datetime.utcnow()
        )
        
        async with self._lock:
            self.jobs[job_id] = result
            await self.pending_requests.put((job_id, request))
        
        return job_id
    
    async def get_status(self, job_id: str) -> Optional[JobResult]:
        """Get current status of a job."""
        async with self._lock:
            return self.jobs.get(job_id)
    
    async def cancel(self, job_id: str) -> bool:
        """Cancel a pending or running job."""
        async with self._lock:
            if job_id not in self.jobs:
                return False
            
            job = self.jobs[job_id]
            if job.status in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED):
                return False
            
            job.status = JobStatus.CANCELLED
            job.completed_at = datetime.utcnow()
            
            if job_id in self._running_tasks:
                self._running_tasks[job_id].cancel()
            
            return True
    
    async def execute_job(self, job_id: str, request: JobRequest, 
                         handler: Callable) -> JobResult:
        """Execute a single job with retry logic."""
        result = self.jobs[job_id]
        result.status = JobStatus.RUNNING
        
        for attempt in range(self.max_retries + 1):
            try:
                result_data = await handler(request)
                result.status = JobStatus.COMPLETED
                result.result_data = result_data
                result.completed_at = datetime.utcnow()
                return result
            except asyncio.CancelledError:
                result.status = JobStatus.CANCELLED
                result.completed_at = datetime.utcnow()
                raise
            except Exception as e:
                if attempt == self.max_retries:
                    result.status = JobStatus.FAILED
                    result.error = str(e)
                    result.completed_at = datetime.utcnow()
                    return result
                await asyncio.sleep(2 ** attempt)  # Exponential backoff
        
        return result
    
    async def worker(self, worker_id: int, handler: Callable):
        """Worker coroutine processing jobs from queue."""
        while True:
            try:
                job_id, request = await asyncio.wait_for(
                    self.pending_requests.get(), 
                    timeout=1.0
                )
            except asyncio.TimeoutError:
                continue
            
            if job_id is None:  # Sentinel to stop worker
                break
            
            task = asyncio.create_task(
                self.execute_job(job_id, request, handler)
            )
            
            async with self._lock:
                self._running_tasks[job_id] = task
            
            try:
                await task
            finally:
                async with self._lock:
                    self._running_tasks.pop(job_id, None)
            
            self.pending_requests.task_done()
    
    async def start(self, handler: Callable):
        """Start worker pool."""
        workers = [
            asyncio.create_task(self.worker(i, handler))
            for i in range(self.max_concurrent_jobs)
        ]
        return workers
    
    async def stop(self):
        """Stop all workers gracefully."""
        for _ in range(self.max_concurrent_jobs):
            await self.pending_requests.put((None, None))
    
    async def get_tenant_jobs(self, tenant_id: str) -> List[JobResult]:
        """Get all jobs for a specific tenant."""
        async with self._lock:
            return [j for j in self.jobs.values() 
                   if j.tenant_id == tenant_id]
    
    def serialize_state(self) -> str:
        """Serialize job queue state to JSON."""
        job_dicts = {jid: job.to_dict() 
                    for jid, job in self.jobs.items()}
        return json.dumps(job_dicts, indent=2)
    
    async def get_metrics(self) -> Dict[str, int]:
        """Get queue metrics."""
        async with self._lock:
            statuses = {}
            for job in self.jobs.values():
                key = f"jobs_{job.status.value}"
                statuses[key] = statuses.get(key, 0) + 1
            
            statuses['pending_queue_size'] = self.pending_requests.qsize()
            statuses['running_tasks'] = len(self._running_tasks)
            
            return statuses
