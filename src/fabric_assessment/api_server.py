"""FastAPI REST server for remote assessment execution."""

from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.responses import JSONResponse, FileResponse
from pydantic import BaseModel
from typing import Optional, Dict, List
import asyncio

# Note: In production, add these imports:
# from fastapi.middleware.cors import CORSMiddleware
# from fastapi.openapi.utils import get_openapi


class AssessmentRequest(BaseModel):
    """Request body for starting an assessment."""
    tenant_id: str
    client_id: str
    output_dir: str = "/tmp/assessments"
    concurrent_workers: int = 4
    resume: bool = False
    checkpoint_path: Optional[str] = None


class JobStatus(BaseModel):
    """Current status of a job."""
    job_id: str
    status: str  # pending, running, completed, failed
    tenant_id: str
    started_at: str
    completed_at: Optional[str] = None
    progress_percent: int = 0
    error: Optional[str] = None


class AssessmentResult(BaseModel):
    """Result of a completed assessment."""
    job_id: str
    health_score: int
    findings_count: int
    critical_count: int
    report_url: str


def create_api_server(job_queue) -> FastAPI:
    """Create and configure FastAPI application."""
    
    app = FastAPI(
        title="Fabric Tenant Assessment API",
        description="Remote API for multi-tenant Fabric assessments",
        version="6.0.0"
    )
    
    # Store job queue reference
    app.job_queue = job_queue
    
    @app.get("/health")
    async def health_check():
        """Health check endpoint."""
        return {
            "status": "healthy",
            "version": "6.0.0",
        }
    
    @app.post("/assess")
    async def start_assessment(request: AssessmentRequest, 
                              background_tasks: BackgroundTasks):
        """Submit an assessment job."""
        try:
            from fabric_assessment.job_queue import JobRequest
            
            job_request = JobRequest(
                tenant_id=request.tenant_id,
                client_id=request.client_id,
                output_dir=request.output_dir,
                concurrent_workers=request.concurrent_workers,
                resume=request.resume,
                checkpoint_path=request.checkpoint_path,
            )
            
            job_id = await app.job_queue.submit(job_request)
            
            return JSONResponse(
                status_code=202,
                content={
                    "job_id": job_id,
                    "status": "accepted",
                    "status_url": f"/jobs/{job_id}",
                    "results_url": f"/results/{job_id}",
                }
            )
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))
    
    @app.get("/jobs/{job_id}")
    async def get_job_status(job_id: str):
        """Get status of a specific job."""
        try:
            result = await app.job_queue.get_status(job_id)
            
            if not result:
                raise HTTPException(status_code=404, detail="Job not found")
            
            return JobStatus(
                job_id=result.job_id,
                status=result.status.value,
                tenant_id=result.tenant_id,
                started_at=result.started_at.isoformat(),
                completed_at=result.completed_at.isoformat() if result.completed_at else None,
                progress_percent=100 if result.status.value == "completed" else 50,
                error=result.error,
            )
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))
    
    @app.get("/jobs/tenant/{tenant_id}")
    async def list_tenant_jobs(tenant_id: str):
        """List all jobs for a tenant."""
        try:
            jobs = await app.job_queue.get_tenant_jobs(tenant_id)
            
            return {
                "tenant_id": tenant_id,
                "jobs": [
                    {
                        "job_id": j.job_id,
                        "status": j.status.value,
                        "started_at": j.started_at.isoformat(),
                    }
                    for j in jobs
                ]
            }
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))
    
    @app.delete("/jobs/{job_id}")
    async def cancel_job(job_id: str):
        """Cancel a pending or running job."""
        try:
            cancelled = await app.job_queue.cancel(job_id)
            
            if not cancelled:
                raise HTTPException(status_code=400, 
                                   detail="Job cannot be cancelled (already completed)")
            
            return {"job_id": job_id, "cancelled": True}
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))
    
    @app.get("/results/{job_id}")
    async def get_results(job_id: str):
        """Get results of a completed assessment."""
        try:
            result = await app.job_queue.get_status(job_id)
            
            if not result:
                raise HTTPException(status_code=404, detail="Job not found")
            
            if result.status.value != "completed":
                raise HTTPException(status_code=202, 
                                   detail="Job not yet completed")
            
            if result.error:
                raise HTTPException(status_code=500, detail=result.error)
            
            return AssessmentResult(
                job_id=result.job_id,
                health_score=result.result_data.get("health_score", 0)
                           if result.result_data else 0,
                findings_count=len(result.result_data.get("findings", []))
                             if result.result_data else 0,
                critical_count=sum(1 for f in result.result_data.get("findings", [])
                                  if f.get("severity") == "critical")
                             if result.result_data else 0,
                report_url=f"/reports/{job_id}",
            )
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))
    
    @app.get("/metrics")
    async def get_queue_metrics():
        """Get job queue metrics."""
        try:
            metrics = await app.job_queue.get_metrics()
            
            return {
                "timestamp": asyncio.get_event_loop().time(),
                "metrics": metrics,
            }
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))
    
    @app.get("/docs")
    async def get_openapi_docs():
        """OpenAPI documentation."""
        return {
            "title": "Fabric Assessment API",
            "version": "6.0.0",
            "endpoints": [
                {"path": "/health", "method": "GET", "description": "Health check"},
                {"path": "/assess", "method": "POST", "description": "Start assessment"},
                {"path": "/jobs/{job_id}", "method": "GET", "description": "Get job status"},
                {"path": "/jobs/{job_id}", "method": "DELETE", "description": "Cancel job"},
                {"path": "/results/{job_id}", "method": "GET", "description": "Get results"},
                {"path": "/metrics", "method": "GET", "description": "Queue metrics"},
            ]
        }
    
    return app


async def run_api_server(host: str = "127.0.0.1", port: int = 8000, 
                        job_queue=None):
    """Start the API server."""
    import uvicorn
    
    if job_queue is None:
        from fabric_assessment.job_queue import AsyncJobQueue
        job_queue = AsyncJobQueue()
    
    app = create_api_server(job_queue)
    
    config = uvicorn.Config(
        app, 
        host=host, 
        port=port, 
        log_level="info"
    )
    server = uvicorn.Server(config)
    await server.serve()
