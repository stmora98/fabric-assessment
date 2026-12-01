[CmdletBinding()]
param(
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
$distPath = Join-Path $repoRoot "dist"
$tempRoot = Join-Path ([System.IO.Path]::GetTempPath()) (
    "fabric-assessment-package-" + [guid]::NewGuid().ToString("N")
)

try {
    & $Python -m build
    if ($LASTEXITCODE -ne 0) {
        throw "La construcción del paquete falló."
    }

    & (Join-Path $PSScriptRoot "New-CustomerPackage.ps1") -Python $Python -DistPath $distPath
    & (Join-Path $PSScriptRoot "New-ReleaseChecksums.ps1") -DistPath $distPath

    New-Item -ItemType Directory -Path $tempRoot | Out-Null
    & $Python -m venv (Join-Path $tempRoot ".venv")
    if ($LASTEXITCODE -ne 0) {
        throw "No se pudo crear el entorno limpio."
    }

    $packagePython = Join-Path $tempRoot ".venv\Scripts\python.exe"
    $wheel = Get-ChildItem -LiteralPath $distPath -Filter "*.whl" |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
    if (-not $wheel) {
        throw "No se encontró un wheel en $distPath."
    }

    $customerZip = Get-ChildItem -LiteralPath $distPath -Filter "fabric-tenant-assessment-portable-*.zip" |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
    if (-not $customerZip) {
        throw "No se encontró el ZIP portable para cliente en $distPath."
    }
    $expandedPackage = Join-Path $tempRoot "portable"
    Expand-Archive -LiteralPath $customerZip.FullName -DestinationPath $expandedPackage
    $forbiddenFiles = Get-ChildItem -LiteralPath $expandedPackage -Recurse -Force |
        Where-Object {
            $_.Name -eq "__pycache__" -or
            $_.Name -like "*.egg-info" -or
            $_.Extension -in @(".pyc", ".pyo") -or
            $_.Name -like ".env*" -or
            $_.Name -eq "out"
        }
    if ($forbiddenFiles) {
        throw "El ZIP portable contiene archivos prohibidos: $($forbiddenFiles.FullName -join ', ')"
    }
    foreach ($relativePath in @(
        "README.md",
        "pyproject.toml",
        "docs\CUSTOMER-PILOT.md",
        "docs\PRIVACIDAD.md",
        "scripts\run-assessment.ps1",
        "scripts\run-webapp.ps1",
        "src\fabric_assessment\__main__.py"
    )) {
        $match = Get-ChildItem -LiteralPath $expandedPackage -Recurse -File |
            Where-Object { $_.FullName.EndsWith($relativePath) } |
            Select-Object -First 1
        if (-not $match) {
            throw "El ZIP portable no contiene $relativePath."
        }
    }

    & $packagePython -m pip install $wheel.FullName
    if ($LASTEXITCODE -ne 0) {
        throw "La instalación del wheel falló."
    }

    & $packagePython -m fabric_assessment --version
    if ($LASTEXITCODE -ne 0) {
        throw "El comando --version falló."
    }

    $smokeOutput = Join-Path $tempRoot "out"
    & $packagePython -m fabric_assessment --demo --output-dir $smokeOutput
    if ($LASTEXITCODE -ne 0) {
        throw "El smoke test demo falló."
    }

    $latestRun = Get-ChildItem -LiteralPath $smokeOutput -Directory |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
    $expectedFiles = @(
        "Assessment_Report.html",
        "Executive_Summary.html",
        "Stakeholder_Summary.html",
        "Assessment_Data.json",
        "Findings.csv",
        "Capacity_Workloads.csv",
        "Run_Diagnostics.json"
    )
    foreach ($name in $expectedFiles) {
        $path = Join-Path $latestRun.FullName $name
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
            throw "El smoke test no generó $name."
        }
    }

    Write-Host "Paquete validado correctamente desde un entorno limpio."
}
finally {
    if (Test-Path -LiteralPath $tempRoot) {
        try {
            Remove-Item -LiteralPath $tempRoot -Recurse -Force -ErrorAction Stop
        }
        catch {
            Write-Warning "No se pudo limpiar el entorno temporal $tempRoot`: $($_.Exception.Message)"
        }
    }
}
