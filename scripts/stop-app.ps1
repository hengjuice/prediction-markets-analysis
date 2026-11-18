$ErrorActionPreference = 'Stop'
$appRoot = Split-Path -Parent $PSScriptRoot
$record = Join-Path $appRoot '.runtime\processes.json'
if (!(Test-Path -LiteralPath $record)) { Write-Output 'No application processes recorded.'; exit }
foreach ($entry in @(Get-Content -LiteralPath $record -Raw | ConvertFrom-Json)) {
    $appProcess = Get-Process -Id $entry.id -ErrorAction SilentlyContinue
    if ($appProcess -and $appProcess.StartTime.ToUniversalTime().ToString('o') -eq $entry.started) {
        & taskkill.exe /PID $appProcess.Id /T /F | Out-Null
    }
}
Remove-Item -LiteralPath $record
Write-Output 'Stopped the application processes started by start-app.ps1.'
