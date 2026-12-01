[CmdletBinding()]
param(
    [string]$OutputDir = "out",
    [string]$HostAddress = "127.0.0.1",
    [ValidateRange(1, 65535)]
    [int]$Port = 5678,
    [string]$ClientId = $env:FABRIC_ASSESSMENT_CLIENT_ID
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot

function Find-Python {
    foreach ($candidate in @("python3", "python")) {
        $command = Get-Command $candidate -ErrorAction SilentlyContinue
        if ($null -ne $command) {
            try {
                & $command.Source --version *> $null
                if ($LASTEXITCODE -eq 0) {
                    return [pscustomobject]@{
                        Command = $command.Source
                        Prefix = @()
                    }
                }
            }
            catch {
                # Ignore unavailable execution aliases and try another launcher.
            }
        }
    }
    $launcher = Get-Command py -ErrorAction SilentlyContinue
    if ($null -ne $launcher) {
        & $launcher.Source -3 --version *> $null
        if ($LASTEXITCODE -eq 0) {
            return [pscustomobject]@{
                Command = $launcher.Source
                Prefix = @("-3")
            }
        }
    }
    throw "Python 3.10 or later was not found."
}

function Invoke-Python {
    param(
        [pscustomobject]$Python,
        [Parameter(ValueFromRemainingArguments = $true)]
        [string[]]$Arguments
    )
    & $Python.Command @($Python.Prefix + $Arguments)
    if ($LASTEXITCODE -ne 0) {
        throw "Python command failed with exit code $LASTEXITCODE."
    }
}

$python = Find-Python
$venvPath = Join-Path $repoRoot ".venv"
$venvPython = Join-Path $venvPath "bin/python"
if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
    $venvPython = Join-Path $venvPath "Scripts/python.exe"
}

if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
    Write-Host "Creating an isolated Python environment..."
    Invoke-Python $python "-m" "venv" $venvPath
    $venvPython = Join-Path $venvPath "bin/python"
    if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
        $venvPython = Join-Path $venvPath "Scripts/python.exe"
    }
}

if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
    throw "The Python virtual environment could not be created."
}

Write-Host "Installing or updating assessment dependencies..."
& $venvPython -m pip install --quiet --upgrade pip
if ($LASTEXITCODE -ne 0) {
    throw "pip upgrade failed with exit code $LASTEXITCODE."
}
& $venvPython -m pip install --quiet -e $repoRoot
if ($LASTEXITCODE -ne 0) {
    throw "Dependency installation failed with exit code $LASTEXITCODE."
}

$version = (& $venvPython -m fabric_assessment --version).Trim()
if ($LASTEXITCODE -ne 0 -or -not $version) {
    throw "The installed assessment version could not be determined."
}

$resolvedOutputDir = if ([System.IO.Path]::IsPathRooted($OutputDir)) {
    $OutputDir
}
else {
    Join-Path $repoRoot $OutputDir
}
$arguments = @(
    "-m", "fabric_assessment.webapp",
    "--output-dir", $resolvedOutputDir,
    "--host", $HostAddress,
    "--port", $Port
)
if ($ClientId) {
    $arguments += @("--client-id", $ClientId)
}

Write-Host "Starting Fabric Tenant Assessment $version at http://$HostAddress`:$Port"
Write-Host "Keep this window open. Press Ctrl+C to stop the webapp."
& $venvPython @arguments
if ($LASTEXITCODE -ne 0) {
    throw "The webapp stopped with exit code $LASTEXITCODE."
}
