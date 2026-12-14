$Exe = "C:\CockroachDB\cockroach-v23.1.30.windows-6.2-amd64\cockroach.exe"

Write-Host "Initializing CockroachDB cluster..."

& $Exe init --insecure --host=localhost:26257

if ($LASTEXITCODE -eq 0) {
    Write-Host "Cluster initialized successfully!"
}
else {
    Write-Host "Initialization failed. Check whether the cluster was already initialized or inspect the node logs."
}