$ErrorActionPreference = 'Stop'
$appRoot = Split-Path -Parent $PSScriptRoot
$runtime = Join-Path $appRoot '.runtime'
$python = Join-Path $appRoot '.venv\Scripts\python.exe'
$backendDir = Join-Path $appRoot 'backend'
$frontendDir = Join-Path $appRoot 'frontend'
$processRecord = Join-Path $runtime 'processes.json'
if (Test-Path -LiteralPath $processRecord) {
    foreach ($entry in @(Get-Content -LiteralPath $processRecord -Raw | ConvertFrom-Json)) {
        $existing = Get-Process -Id $entry.id -ErrorAction SilentlyContinue
        if ($existing -and $existing.StartTime.ToUniversalTime().ToString('o') -eq $entry.started) {
            throw 'The application is already starting or running. Use scripts\stop-app.ps1 first.'
        }
    }
}
foreach ($port in @(8000, 5173)) {
    if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
        throw "Port $port is already in use. Stop the existing application before starting another copy."
    }
}
New-Item -ItemType Directory -Path $runtime -Force | Out-Null
if (!(Test-Path -LiteralPath $python)) {
    & uv venv (Join-Path $appRoot '.venv')
    if ($LASTEXITCODE) { throw 'Could not create Python environment' }
}
& uv pip install --python $python -r (Join-Path $backendDir 'requirements.txt')
if ($LASTEXITCODE) { throw 'Could not install backend dependencies' }
Push-Location $backendDir
try {
    & $python -m alembic upgrade head
    if ($LASTEXITCODE) { throw 'Database migration failed' }
} finally { Pop-Location }
if (!(Test-Path -LiteralPath (Join-Path $frontendDir 'node_modules\vite\bin\vite.js'))) {
    Push-Location $frontendDir
    try { & npm.cmd ci; if ($LASTEXITCODE) { throw 'Could not install frontend dependencies' } }
    finally { Pop-Location }
}
$backendProcess = Start-Process -FilePath $python -ArgumentList @('-m','uvicorn','app.main:app','--host','0.0.0.0','--port','8000') -WorkingDirectory $backendDir -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $runtime 'backend.log') -RedirectStandardError (Join-Path $runtime 'backend-error.log')
try {
    $node = (Get-Command node).Source
    $vite = Join-Path $frontendDir 'node_modules\vite\bin\vite.js'
    $frontendProcess = Start-Process -FilePath $node -ArgumentList @("`"$vite`"",'--host','0.0.0.0','--port','5173','--strictPort') -WorkingDirectory $frontendDir -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $runtime 'frontend.log') -RedirectStandardError (Join-Path $runtime 'frontend-error.log')
    @($backendProcess, $frontendProcess) | ForEach-Object {
        @{ id=$_.Id; started=$_.StartTime.ToUniversalTime().ToString('o') }
    } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $runtime 'processes.json')
} catch {
    & taskkill.exe /PID $backendProcess.Id /T /F | Out-Null
    throw
}
Write-Output 'Started application. Open http://localhost:5173. Logs are in .runtime; use scripts\stop-app.ps1 to stop these processes.'
