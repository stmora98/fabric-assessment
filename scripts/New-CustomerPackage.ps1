[CmdletBinding()]
param(
    [string]$Python = "python",
    [string]$DistPath = ".\dist"
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
$resolvedDist = New-Item -ItemType Directory -Path $DistPath -Force
$version = (& $Python -m fabric_assessment --version).Trim()
if ($LASTEXITCODE -ne 0 -or -not $version) {
    throw "No se pudo determinar la versión de la aplicación."
}

$packageName = "fabric-tenant-assessment-portable-$version"
$stageRoot = Join-Path ([System.IO.Path]::GetTempPath()) (
    "fabric-assessment-stage-" + [guid]::NewGuid().ToString("N")
)
$packageRoot = Join-Path $stageRoot $packageName
$zipPath = Join-Path $resolvedDist.FullName "$packageName.zip"

try {
    New-Item -ItemType Directory -Path $packageRoot | Out-Null
    foreach ($file in @("README.md", "LICENSE", "pyproject.toml")) {
        Copy-Item -LiteralPath (Join-Path $repoRoot $file) -Destination $packageRoot
    }
    foreach ($folder in @("docs", "scripts", "src")) {
        Copy-Item -LiteralPath (Join-Path $repoRoot $folder) -Destination $packageRoot -Recurse
    }

    $compiledFiles = Get-ChildItem -LiteralPath $packageRoot -Recurse -File |
        Where-Object { $_.Extension -in @(".pyc", ".pyo") }
    foreach ($file in $compiledFiles) {
        Remove-Item -LiteralPath $file.FullName -ErrorAction Stop
    }
    $cacheDirectories = Get-ChildItem -LiteralPath $packageRoot -Recurse -Directory |
        Where-Object {
            $_.Name -eq "__pycache__" -or
            $_.Name.EndsWith(".egg-info") -or
            $_.Name -eq "out"
        } |
        Sort-Object { $_.FullName.Length } -Descending
    foreach ($directory in $cacheDirectories) {
        Remove-Item -LiteralPath $directory.FullName -Recurse -Force -ErrorAction Stop
    }

    if (Test-Path -LiteralPath $zipPath) {
        Remove-Item -LiteralPath $zipPath -ErrorAction Stop
    }
    Compress-Archive -LiteralPath $packageRoot -DestinationPath $zipPath -CompressionLevel Optimal
    Write-Host "Paquete portable generado en $zipPath"
}
finally {
    if (Test-Path -LiteralPath $stageRoot) {
        try {
            Remove-Item -LiteralPath $stageRoot -Recurse -Force -ErrorAction Stop
        }
        catch {
            Write-Warning "No se pudo limpiar el staging temporal $stageRoot`: $($_.Exception.Message)"
        }
    }
}
