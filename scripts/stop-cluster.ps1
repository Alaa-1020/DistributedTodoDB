$ScriptDir = $PSScriptRoot


foreach ($Node in @(3, 2, 1)) {

Write-Host "Stopping Node $Node..."

& "$ScriptDir\stop-node.ps1" -Node $Node
}

Write-Host "Cluster shutdown commands completed."