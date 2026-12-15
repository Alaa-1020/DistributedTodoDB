. "$PSScriptRoot\config.ps1"
$Nodes = @(
    @{
        Name = "node1"
        Port = 26257
        HttpPort = 8080
    },
    @{
        Name = "node2"
        Port = 26258
        HttpPort = 8081
    },
    @{
        Name = "node3"
        Port = 26259
        HttpPort = 8082
    }
)

$JoinAddresses = "localhost:26257,localhost:26258,localhost:26259"

foreach ($Node in $Nodes) {

    $Name = $Node.Name
    $Port = $Node.Port
    $HttpPort = $Node.HttpPort

    $Store = Join-Path $Root $Name
    $LogDir = Join-Path $Root "logs"

    New-Item -ItemType Directory -Force -Path $Store, $LogDir | Out-Null

    $Arguments = @(
        "start",
        "--insecure",
        "--store=`"$Store`"",
        "--listen-addr=localhost:$Port",
        "--http-addr=localhost:$HttpPort",
        "--join=$JoinAddresses"
    )

    Write-Host "Starting $Name on port $Port..."

    $Process = Start-Process `
        -FilePath $Exe `
        -ArgumentList $Arguments `
        -PassThru `
        -RedirectStandardOutput "$LogDir\$Name-output.log" `
        -RedirectStandardError "$LogDir\$Name-error.log"

    $Process.Id | Set-Content "$Store\cockroach.pid"

    Start-Sleep -Seconds 3
}

Write-Host "All three node processes have been launched."
