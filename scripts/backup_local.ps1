param(
    [Parameter(Mandatory)][string]$Destination,
    [switch]$RegisterDaily
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$destinationPath = [IO.Path]::GetFullPath($Destination)
if ($RegisterDaily) {
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument (
        '-NoProfile -File "{0}" -Destination "{1}"' -f $PSCommandPath, $destinationPath
    ) -WorkingDirectory $root
    Register-ScheduledTask -TaskName 'AgentGuard daily backup' -Action $action -Trigger (
        New-ScheduledTaskTrigger -Daily -At 2am
    ) -Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable)
    return
}
Push-Location $root
try {
    $batch = [Guid]::NewGuid().ToString('N')
    $run = Join-Path $destinationPath ((Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + $batch)
    New-Item -ItemType Directory -Path $run | Out-Null
    $scripts = Join-Path $root 'scripts'
    docker compose run --rm --no-deps -e PGHOST=postgres -v "${run}:/backup" -v "${scripts}:/scripts:ro" postgres sh /scripts/backup_postgres.sh /backup/postgres.dump
    if ($LASTEXITCODE) { throw 'Postgres backup failed' }
    docker compose run --rm --no-deps -v "${run}:/backup" --entrypoint python seed scripts/backup_object_store.py /backup/objects
    if ($LASTEXITCODE) { throw 'Object storage backup failed' }
    Write-Output "Completed backup in $run"
} finally {
    Pop-Location
}
