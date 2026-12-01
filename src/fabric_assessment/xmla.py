"""Read-only XMLA probe for Windows installations with ADOMD.NET."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path


XMLA_QUERY = "SELECT [Name] FROM $SYSTEM.TMSCHEMA_TABLES"
XMLA_SCRIPT = r"""
$ErrorActionPreference = "Stop"
$assembly = "C:\Program Files\Microsoft.NET\ADOMD.NET\160\Microsoft.AnalysisServices.AdomdClient.dll"
if (!(Test-Path $assembly)) {
    throw "ADOMD.NET assembly not found: $assembly"
}
Add-Type -Path $assembly
$connection = New-Object Microsoft.AnalysisServices.AdomdClient.AdomdConnection
$connection.ConnectionString = "Data Source=powerbi://api.powerbi.com/v1.0/myorg/Microsoft Fabric Capacity Metrics;Initial Catalog=Fabric Capacity Metrics;"
$connection.AccessToken = [Microsoft.AnalysisServices.AdomdClient.AccessToken]::new(
    $env:FABRIC_XMLA_TOKEN,
    [DateTimeOffset]::UtcNow.AddMinutes(30),
    $null
)
$connection.Open()
$command = $connection.CreateCommand()
$command.CommandText = "SELECT [Name] FROM `$SYSTEM.TMSCHEMA_TABLES"
$reader = $command.ExecuteReader()
$rows = @()
while ($reader.Read()) {
    $rows += [ordered]@{ Name = [string]$reader["Name"] }
}
$reader.Close()
$connection.Close()
ConvertTo-Json -InputObject $rows -Compress
"""


def probe_xmla(access_token: str) -> list[dict]:
    """Return model table names through XMLA without persisting the token."""
    if os.name != "nt":
        raise RuntimeError("XMLA ADOMD probe currently requires Windows.")
    env = os.environ.copy()
    env["FABRIC_XMLA_TOKEN"] = access_token
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", XMLA_SCRIPT],
        capture_output=True,
        text=True,
        timeout=90,
        env=env,
        check=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        detail = detail.replace(access_token, "[redacted]")
        raise RuntimeError(f"XMLA probe failed: {detail[:1000]}")
    payload = json.loads(result.stdout or "[]")
    return payload if isinstance(payload, list) else [payload]
