[CmdletBinding()]
param(
    [string]$DistPath = ".\dist"
)

$ErrorActionPreference = "Stop"
$resolvedDist = Resolve-Path -LiteralPath $DistPath
$artifacts = Get-ChildItem -LiteralPath $resolvedDist -File |
    Where-Object { $_.Name -ne "SHA256SUMS.txt" } |
    Sort-Object Name

if (-not $artifacts) {
    throw "No se encontraron artefactos en $resolvedDist."
}

$lines = foreach ($artifact in $artifacts) {
    $hash = Get-FileHash -LiteralPath $artifact.FullName -Algorithm SHA256
    "$($hash.Hash.ToLowerInvariant())  $($artifact.Name)"
}

$checksumPath = Join-Path $resolvedDist "SHA256SUMS.txt"
$lines | Set-Content -LiteralPath $checksumPath -Encoding ascii
Write-Host "Checksums generados en $checksumPath"
