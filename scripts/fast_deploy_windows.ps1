param(
    [string]$EnvFile = ".env"
)

$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$rootDir = Split-Path -Parent $scriptDir
$envPath = Join-Path $rootDir $EnvFile

if (-not (Test-Path $envPath)) {
    throw "env file not found: $envPath"
}

$vars = @{}
Get-Content $envPath | ForEach-Object {
    $line = $_.Trim()
    if (-not $line -or $line.StartsWith("#")) {
        return
    }
    if ($line -match "^([^=]+)=(.*)$") {
        $vars[$matches[1].Trim()] = $matches[2].Trim().Trim([char]34)
    }
}

$ec2Host = $vars["EC2_HOST"]
$ec2User = if ($vars.ContainsKey("EC2_USER") -and $vars["EC2_USER"]) { $vars["EC2_USER"] } else { "ec2-user" }
$sshKey = $vars["EC2_SSH_KEY"]
$appDir = if ($vars.ContainsKey("HEADLESS_APP_DIR") -and $vars["HEADLESS_APP_DIR"]) { $vars["HEADLESS_APP_DIR"] } else { "/home/ec2-user/headless" }
$containerName = if ($vars.ContainsKey("HEADLESS_CONTAINER_NAME") -and $vars["HEADLESS_CONTAINER_NAME"]) { $vars["HEADLESS_CONTAINER_NAME"] } else { "headless" }

if (-not $ec2Host) {
    throw "EC2_HOST is missing in $envPath"
}
if (-not $sshKey) {
    throw "EC2_SSH_KEY is missing in $envPath"
}

$target = "$ec2User@$ec2Host"
$sshArgs = @("-i", $sshKey, $target)
$scpArgs = @("-i", $sshKey)

Write-Host "[fast-deploy] ensuring remote directories exist"
& ssh @sshArgs "mkdir -p '$appDir/src'"

Write-Host "[fast-deploy] clearing remote bytecode cache BEFORE sync..."
& ssh @sshArgs "find $appDir/src -name '*.pyc' -delete 2>/dev/null || true; find $appDir/src -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true"

Write-Host "[fast-deploy] syncing src/ (source only, no __pycache__)"
& ssh @sshArgs "find $appDir/src -type d -name '__pycache__' -exec rm -rf {} + 2>/dev/null || true" 
& scp @scpArgs -r (Join-Path $rootDir "src\*") "$($target):$appDir/src/"

Write-Host "[fast-deploy] syncing control_config.yaml"
& scp @scpArgs (Join-Path $rootDir "control_config.yaml") "$($target):$appDir/control_config.yaml"

Write-Host "[fast-deploy] clearing bytecode cache again (in case SCP synced any)..."
& ssh @sshArgs "find $appDir/src -name '*.pyc' -delete 2>/dev/null || true; find $appDir/src -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true"

Write-Host "[fast-deploy] restarting container $containerName"
& ssh @sshArgs "docker restart $containerName"

Write-Host "[fast-deploy] verifying"
& ssh @sshArgs "docker ps --filter name=$containerName --format '{{.Names}} {{.Status}} {{.Image}}'"
& ssh @sshArgs "docker logs --tail 80 $containerName 2>&1 | grep -iE 'live_headless_starting|tp_config_load_failed|No module named PIL|Traceback|ModuleNotFoundError|error' || true"
