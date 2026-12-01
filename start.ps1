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
    Write-Host ".env olusturuldu. LLM ayarini (yerel Ollama ya da OPENAI_API_KEY) kontrol edip tekrar calistir." -ForegroundColor Yellow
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

# Update dependencies when an older install is missing newer ones (e.g. mcp for Notion)
.\.venv\Scripts\python -c "import mcp" 2>$null
if ($LASTEXITCODE -ne 0) { .\.venv\Scripts\python -m pip install -r backend\requirements.txt }

function Get-EnvValue($name) {
    $m = Select-String -Path .env -Pattern "^\s*$name\s*=\s*(.+?)\s*$" | Select-Object -First 1
    if ($m) { return $m.Matches[0].Groups[1].Value }
    return $null
}

# Local LLM: make sure Ollama is running and the model is downloaded
$baseUrl = Get-EnvValue "OPENAI_BASE_URL"
if ($baseUrl -and $baseUrl -match '11434') {
    try { Invoke-RestMethod "http://127.0.0.1:11434/api/version" -TimeoutSec 2 | Out-Null }
    catch {
        Write-Host "Ollama baslatiliyor..." -ForegroundColor Cyan
        Start-Process ollama -ArgumentList "serve" -WindowStyle Hidden
        Start-Sleep 3
    }
    $model = Get-EnvValue "OPENAI_MODEL"
    if ($model -and -not ((ollama list) -match [regex]::Escape($model))) {
        Write-Host "$model indiriliyor..." -ForegroundColor Cyan
        ollama pull $model
    }
}

$port = 8000
$p = Get-EnvValue "PORT"
if ($p) { $port = [int]$p }

Start-Job -ScriptBlock { param($p) Start-Sleep 8; Start-Process "http://localhost:$p" } -ArgumentList $port | Out-Null
.\.venv\Scripts\python -m uvicorn backend.app.main:app --host 127.0.0.1 --port $port
