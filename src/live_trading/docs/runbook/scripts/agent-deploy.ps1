param(
    [Parameter(Position = 0)]
    [string]$Action = "config",

    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Rest
)

$ErrorActionPreference = "Stop"
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonScript = Join-Path $scriptDir "agent_runbook_deploy.py"

$python = Get-Command python -ErrorAction SilentlyContinue
if ($python) {
    & python $pythonScript $Action @Rest
    exit $LASTEXITCODE
}

$python = Get-Command python3 -ErrorAction SilentlyContinue
if ($python) {
    & python3 $pythonScript $Action @Rest
    exit $LASTEXITCODE
}

$python = Get-Command py -ErrorAction SilentlyContinue
if ($python) {
    & py -3 $pythonScript $Action @Rest
    exit $LASTEXITCODE
}

throw "Python 3 was not found. Install Python 3 or add it to PATH."
