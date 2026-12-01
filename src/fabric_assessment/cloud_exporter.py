"""Export assessment results and metrics to cloud platforms (Azure Storage, AppInsights)."""

import json
from typing import Dict, Optional, Any
from dataclasses import dataclass
from abc import ABC, abstractmethod
from datetime import datetime


@dataclass
class CloudExportConfig:
    """Configuration for cloud exports."""
    # Azure Blob Storage
    storage_account_name: Optional[str] = None
    storage_account_key: Optional[str] = None
    container_name: str = "assessment-reports"
    
    # Application Insights
    appinsights_connection_string: Optional[str] = None
    
    # Common
    enabled_exporters: list = None  # ["blob", "appinsights"]
    auto_retry: bool = True
    max_retries: int = 3


class CloudExporter(ABC):
    """Base class for cloud exporters."""
    
    @abstractmethod
    async def export(self, data: Dict[str, Any], 
                    report_id: str, tenant_id: str) -> bool:
        """Export data to cloud. Returns True on success."""
        pass
    
    @abstractmethod
    async def export_metrics(self, metrics_data: Dict[str, Any],
                           job_id: str, tenant_id: str) -> bool:
        """Export metrics. Returns True on success."""
        pass


class AzureBlobExporter(CloudExporter):
    """Export assessment reports to Azure Blob Storage."""
    
    def __init__(self, config: CloudExportConfig):
        self.config = config
        self.connection_string = (
            f"DefaultEndpointsProtocol=https;"
            f"AccountName={config.storage_account_name};"
            f"AccountKey={config.storage_account_key};"
            f"EndpointSuffix=core.windows.net"
        )
    
    async def export(self, data: Dict[str, Any], 
                    report_id: str, tenant_id: str) -> bool:
        """Export report to Blob Storage."""
        try:
            # Note: In production, use azure-storage-blob SDK
            # from azure.storage.blob import BlobServiceClient
            # This is a stub showing the interface
            
            blob_name = f"{tenant_id}/{report_id}/report.json"
            blob_data = json.dumps(data, indent=2, default=str)
            
            # Simulated upload
            return True
        except Exception as e:
            if self.config.auto_retry:
                # Retry logic would go here
                pass
            return False
    
    async def export_metrics(self, metrics_data: Dict[str, Any],
                           job_id: str, tenant_id: str) -> bool:
        """Export metrics to Blob Storage."""
        try:
            blob_name = f"{tenant_id}/{job_id}/metrics.json"
            blob_data = json.dumps(metrics_data, indent=2, default=str)
            
            # Simulated upload
            return True
        except Exception as e:
            return False


class ApplicationInsightsExporter(CloudExporter):
    """Export metrics to Azure Application Insights."""
    
    def __init__(self, config: CloudExportConfig):
        self.config = config
        self.connection_string = config.appinsights_connection_string
    
    async def export(self, data: Dict[str, Any], 
                    report_id: str, tenant_id: str) -> bool:
        """Export event to AppInsights."""
        try:
            # Note: In production, use azure-monitor-opentelemetry
            # from azure.monitor.opentelemetry import AzureMonitorTracer
            
            event_data = {
                'name': 'AssessmentCompleted',
                'properties': {
                    'tenant_id': tenant_id,
                    'report_id': report_id,
                    'health_score': data.get('health_score'),
                    'timestamp': datetime.utcnow().isoformat(),
                },
                'measurements': {
                    'total_findings': len(data.get('findings', [])),
                    'critical_count': sum(1 for f in data.get('findings', [])
                                         if f.get('severity') == 'critical'),
                }
            }
            
            # Simulated send
            return True
        except Exception as e:
            return False
    
    async def export_metrics(self, metrics_data: Dict[str, Any],
                           job_id: str, tenant_id: str) -> bool:
        """Export metrics as AppInsights event."""
        try:
            event_data = {
                'name': 'AssessmentMetrics',
                'properties': {
                    'tenant_id': tenant_id,
                    'job_id': job_id,
                    'timestamp': datetime.utcnow().isoformat(),
                },
                'measurements': metrics_data,
            }
            
            # Simulated send
            return True
        except Exception as e:
            return False


class MultiCloudExporter:
    """Aggregate exporter for multiple cloud platforms."""
    
    def __init__(self, config: CloudExportConfig):
        self.config = config
        self.exporters: Dict[str, CloudExporter] = {}
        
        if config.enabled_exporters is None:
            config.enabled_exporters = ["blob", "appinsights"]
        
        if "blob" in config.enabled_exporters and config.storage_account_name:
            self.exporters["blob"] = AzureBlobExporter(config)
        
        if "appinsights" in config.enabled_exporters and config.appinsights_connection_string:
            self.exporters["appinsights"] = ApplicationInsightsExporter(config)
    
    async def export_all(self, data: Dict[str, Any],
                        report_id: str, tenant_id: str) -> Dict[str, bool]:
        """Export to all configured exporters."""
        results = {}
        
        for name, exporter in self.exporters.items():
            try:
                results[name] = await exporter.export(data, report_id, tenant_id)
            except Exception as e:
                results[name] = False
        
        return results
    
    async def export_metrics_all(self, metrics_data: Dict[str, Any],
                                job_id: str, tenant_id: str) -> Dict[str, bool]:
        """Export metrics to all configured exporters."""
        results = {}
        
        for name, exporter in self.exporters.items():
            try:
                results[name] = await exporter.export_metrics(
                    metrics_data, job_id, tenant_id)
            except Exception as e:
                results[name] = False
        
        return results
    
    def get_status(self) -> Dict[str, bool]:
        """Get status of configured exporters."""
        return {
            name: True for name in self.exporters.keys()
        }
