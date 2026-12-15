. "$PSScriptRoot\config.ps1"
Write-Host "Initializing CockroachDB cluster..."

& $Exe init --insecure --host=localhost:26257

if ($LASTEXITCODE -eq 0) {
    Write-Host "Cluster initialized successfully!"
}
else {
    Write-Host "Initialization failed. Check whether the cluster was already initialized or inspect the node logs."
}