# AvatarAI launcher: sets up the venv + frontend on first run, then starts the server.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv")) {
    Write-Host "Python ortami kuruluyor..." -ForegroundColor Cyan
    python -m venv .venv
    .\.venv\Scripts\python -m pip install --upgrade pip
    .\.venv\Scripts\python -m pip install -r backend\requirements.txt
}
if (-not (Test-Path ".env")) {
    Copy-Item .env.example .env
    Write-Host ".env olusturuldu. OPENAI_API_KEY degerini doldurup tekrar calistir." -ForegroundColor Yellow
    notepad .env
    exit 1
}
if (-not (Test-Path "frontend\dist")) {
    Write-Host "Arayuz derleniyor..." -ForegroundColor Cyan
    Push-Location frontend
    npm install
    npm run build
    Pop-Location
}

$port = 8000
$line = Select-String -Path .env -Pattern '^\s*PORT\s*=\s*(\d+)' | Select-Object -First 1
if ($line) { $port = [int]$line.Matches[0].Groups[1].Value }

Start-Job -ScriptBlock { param($p) Start-Sleep 8; Start-Process "http://localhost:$p" } -ArgumentList $port | Out-Null
.\.venv\Scripts\python -m uvicorn backend.app.main:app --host 127.0.0.1 --port $port
