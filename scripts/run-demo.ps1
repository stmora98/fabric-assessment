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
        try {
            & $launcher.Source -3 --version *> $null
            if ($LASTEXITCODE -eq 0) {
                return [pscustomobject]@{
                    Command = $launcher.Source
                    Prefix = @("-3")
                }
            }
        } catch {
            # Continue to the explicit installation error below.
        }
    }
    return $null
}

$python = Find-Python
if (-not $python) {
    throw "Python 3 was not found."
}

& $python.Command @($python.Prefix + @("-m", "fabric_assessment", "--demo", "--output-dir", "out"))
if ($LASTEXITCODE -ne 0) {
    throw "Demo assessment failed with exit code $LASTEXITCODE."
}
