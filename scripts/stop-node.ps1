
param(
    [ValidateSet(1, 2, 3)]
    [int]$Node
)

. "$PSScriptRoot\config.ps1"

$Store = Join-Path $Root "node$Node"
$PidFile = Join-Path $Store "cockroach.pid"

Write-Host "Stopping Node $Node..."

if (!(Test-Path $PidFile)) {
    Write-Host "PID file not found for Node $Node."
    exit 1
}

$ProcessId = [int](Get-Content $PidFile)

$Process = Get-CimInstance Win32_Process `
    -Filter "ProcessId = $ProcessId"

if ($null -eq $Process) {
    Write-Host "Node $Node is already stopped."
    Remove-Item $PidFile -ErrorAction SilentlyContinue
    exit 0
}

if ($Process.ExecutablePath -ne $Exe -or
    $Process.CommandLine -notlike "*--store=*$Store*") {
    Write-Host "PID does not match Node $Node. Refusing to stop it."
    exit 1
}

Stop-Process -Id $ProcessId

Write-Host "Node $Node process stopped."
Remove-Item $PidFile -ErrorAction SilentlyContinue
