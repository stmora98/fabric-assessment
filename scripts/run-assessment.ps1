param(
    [string]$TenantId,
    [string]$ClientId = $env:FABRIC_ASSESSMENT_CLIENT_ID,
    [string]$OutputDir = "out",
    [string]$CapacityEventsFile,
    [switch]$DisableEventhouseAuto,
    [ValidateRange(1, 30)]
    [int]$CapacityEventsLookbackDays = 7,
    [switch]$Demo,
    [switch]$Resume,
    [switch]$Technical,
    [int]$PacingMs = 0,
    [switch]$VerboseLogging
)

$ErrorActionPreference = "Stop"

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
            } catch {
                # Ignore Windows Store execution aliases and try the next launcher.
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
    throw "Python 3 was not found. Azure Cloud Shell normally includes Python. Install Python 3 and retry."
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

function Test-Endpoint {
    param([string]$Uri)
    try {
        $response = Invoke-WebRequest -Uri $Uri -Method Head -UseBasicParsing -TimeoutSec 10
        return $true
    } catch {
        if ($_.Exception.Response) {
            return $true
        }
        Write-Warning "Could not reach $Uri. Check proxy or outbound network rules."
        return $false
    }
}

function Invoke-Preflight {
    param(
        [string]$Tenant,
        [string]$ApplicationId
    )
    if ($Tenant -notmatch "^[0-9a-fA-F-]{36}$" -and $Tenant -notmatch "^[A-Za-z0-9][A-Za-z0-9.-]+$") {
        throw "TenantId must be an Entra tenant GUID or tenant domain."
    }
    if ($ApplicationId -notmatch "^[0-9a-fA-F-]{8}-[0-9a-fA-F-]{4}-[0-9a-fA-F-]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$") {
        throw "ClientId must be the Application (client) ID GUID of the approved app."
    }
    Write-Host "Running connectivity preflight..."
    [void](Test-Endpoint "https://login.microsoftonline.com")
    [void](Test-Endpoint "https://api.powerbi.com")
    [void](Test-Endpoint "https://api.fabric.microsoft.com")
}

if (-not $Demo -and -not $TenantId) {
    $TenantId = Read-Host "Customer Entra tenant ID (GUID or domain)"
}
if (-not $Demo -and -not $ClientId) {
    $ClientId = Read-Host "Application (client) ID of the approved Fabric Assessment app"
}
if (-not $Demo -and (-not $TenantId -or -not $ClientId)) {
    throw "TenantId and ClientId are required for a live assessment."
}
if ($CapacityEventsFile -and -not (Test-Path -LiteralPath $CapacityEventsFile -PathType Leaf)) {
    throw "CapacityEventsFile does not exist: $CapacityEventsFile"
}

$python = Find-Python
$venvPath = Join-Path (Get-Location) ".venv"
$venvPython = Join-Path $venvPath "bin/python"
if (-not (Test-Path $venvPython)) {
    $venvPython = Join-Path $venvPath "Scripts/python.exe"
}

if (-not (Test-Path $venvPython)) {
    Write-Host "Creating an isolated Python environment..."
    Invoke-Python $python "-m" "venv" $venvPath
    $venvPython = Join-Path $venvPath "bin/python"
    if (-not (Test-Path $venvPython)) {
        $venvPython = Join-Path $venvPath "Scripts/python.exe"
    }
}

if (-not (Test-Path $venvPython)) {
    throw "The Python virtual environment could not be created."
}

if (-not $Demo) {
    Invoke-Preflight -Tenant $TenantId -ApplicationId $ClientId
}

Write-Host "Installing or updating assessment dependencies..."
& $venvPython -m pip install --quiet --upgrade pip
if ($LASTEXITCODE -ne 0) {
    throw "pip upgrade failed with exit code $LASTEXITCODE."
}
& $venvPython -m pip install --quiet -e .
if ($LASTEXITCODE -ne 0) {
    throw "Dependency installation failed with exit code $LASTEXITCODE."
}
$arguments = @("-m", "fabric_assessment")
if ($Demo) {
    $arguments += @("--demo", "--output-dir", $OutputDir)
} else {
    $arguments += @(
        "--tenant-id", $TenantId,
        "--client-id", $ClientId,
        "--auth", "device-code",
        "--output-dir", $OutputDir
    )
}
if ($CapacityEventsFile) {
    $arguments += @("--capacity-events-file", $CapacityEventsFile)
}
if ($DisableEventhouseAuto) {
    $arguments += "--no-capacity-eventhouse-auto"
}
$arguments += @("--capacity-events-lookback-days", $CapacityEventsLookbackDays)
if ($Resume) {
    $arguments += "--resume"
}
if (-not $PSBoundParameters.ContainsKey("PacingMs")) {
    # Nivel 2 is part of every standard assessment. Keep a gentle default
    # pacing for the additional tenant-wide refresh health calls.
    $PacingMs = 250
}
Write-Host "Nivel 2 (salud técnica) incluido. Se recomienda ejecutar en una ventana de bajo tráfico."
if ($PacingMs -gt 0) {
    $arguments += @("--request-pacing-ms", $PacingMs)
}
if ($VerboseLogging) {
    $arguments += "--verbose"
}

Write-Host "Starting read-only Fabric assessment..."
& $venvPython @arguments
if ($LASTEXITCODE -ne 0) {
    throw "Assessment failed with exit code $LASTEXITCODE."
}
$latestRun = Get-ChildItem $OutputDir -Directory | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ($latestRun) {
    $archivePath = Join-Path $OutputDir ("Fabric_Assessment_{0}.zip" -f $latestRun.Name)
    if (Test-Path $archivePath) {
        Remove-Item $archivePath -Force
    }
    Compress-Archive -Path (Join-Path $latestRun.FullName "*") -DestinationPath $archivePath
    Write-Host "Assessment completed. Reports are under '$($latestRun.FullName)'."
    Write-Host "Shareable ZIP package: $archivePath"
}
