# Shared settings for the cluster scripts.
# Set these environment variables if your paths differ from the defaults.
$Exe = if ($env:COCKROACH_EXE) { $env:COCKROACH_EXE } else { "C:\CockroachDB\cockroach-v23.1.30.windows-6.2-amd64\cockroach.exe" }
$Root = if ($env:CRDB_ROOT) { $env:CRDB_ROOT } else { "C:\CockroachDB\TodoCluster" }
