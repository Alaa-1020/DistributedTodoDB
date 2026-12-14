
$Exe = "C:\CockroachDB\cockroach-v23.1.30.windows-6.2-amd64\cockroach.exe"
$Root = "C:\CockroachDB\TodoCluster"
$Store = Join-Path $Root "node3"
$LogDir = Join-Path $Root "logs"

# Make sure the required folders exist
New-Item -ItemType Directory -Force -Path $Store, $LogDir | Out-Null

Write-Host "Starting Node 3..."

$StartParams = @{
    FilePath = $Exe
    ArgumentList = @(
        "start",
        "--insecure",
        "--store=$Store",
        "--listen-addr=localhost:26259",
        "--http-addr=localhost:8082",
        "--join=localhost:26257,localhost:26258,localhost:26259"
    )
    RedirectStandardOutput = "$LogDir\node3-output.log"
    RedirectStandardError = "$LogDir\node3-error.log"
    PassThru = $true
}

$Process = Start-Process @StartParams

if ($null -ne $Process) {
    $Process.Id | Set-Content "$Store\cockroach.pid"
    Write-Host "Node 3 started with PID: $($Process.Id)"
}
else {
    Write-Host "Failed to start Node 3."
}
