. "$PSScriptRoot\config.ps1"
$Store = Join-Path $Root "node1"
$LogDir = Join-Path $Root "logs"

# Make sure the required folders exist
New-Item -ItemType Directory -Force -Path $Store, $LogDir | Out-Null

Write-Host "Starting Node 1..."

$StartParams = @{
    FilePath = $Exe
    ArgumentList = @(
        "start",
        "--insecure",
        "--store=`"$Store`"",
        "--listen-addr=localhost:26257",
        "--http-addr=localhost:8080",
        "--join=localhost:26257,localhost:26258,localhost:26259"
    )
    RedirectStandardOutput = "$LogDir\node1-output.log"
    RedirectStandardError = "$LogDir\node1-error.log"
    PassThru = $true
}

$Process = Start-Process @StartParams

if ($null -ne $Process) {
    $Process.Id | Set-Content "$Store\cockroach.pid"
    Write-Host "Node 1 started with PID: $($Process.Id)"
}
else {
    Write-Host "Failed to start Node 1."
}
