<#
  ClipForge launcher (Windows PowerShell 5.1+ / PowerShell 7)
  Usage:  .\run.ps1            # first run installs everything
          .\run.ps1 -Port 8080 -SkipInstall
#>
param(
    [int]$Port = 8000,
    [switch]$SkipInstall
)
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

# 1. Virtual environment ------------------------------------------------------
if (-not (Test-Path -LiteralPath ".venv\Scripts\python.exe")) {
    Write-Host "Creating virtual environment..." -ForegroundColor Cyan
    if (Get-Command py -ErrorAction SilentlyContinue) { & py -3 -m venv .venv } else { & python -m venv .venv }
}
$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

# 2. Dependencies (re-installed only when requirements.txt changes) -----------
$stamp = ".venv\.requirements.hash"
$hash = (Get-FileHash -LiteralPath "requirements.txt" -Algorithm SHA256).Hash
if (-not $SkipInstall -and ((-not (Test-Path $stamp)) -or ((Get-Content $stamp -Raw).Trim() -ne $hash))) {
    Write-Host "Installing dependencies (first run can take several minutes)..." -ForegroundColor Cyan
    & $py -m pip install --upgrade pip
    & $py -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
    Set-Content -LiteralPath $stamp -Value $hash
}

# 3. .env with a generated secret key -----------------------------------------
if (-not (Test-Path -LiteralPath ".env")) {
    Copy-Item ".env.example" ".env"
}
$envText = Get-Content -LiteralPath ".env" -Raw
if ($envText -match "(?m)^SECRET_KEY=\s*$") {
    $bytes = New-Object byte[] 48
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $key = -join ($bytes | ForEach-Object { $_.ToString("x2") })
    $envText = $envText -replace "(?m)^SECRET_KEY=\s*$", "SECRET_KEY=$key"
    Set-Content -LiteralPath ".env" -Value $envText -NoNewline
    Write-Host "Generated SECRET_KEY in .env" -ForegroundColor Green
}

# 4. External tool checks -----------------------------------------------------
$ffmpegCfg = "ffmpeg"
$m = [regex]::Match($envText, "(?m)^FFMPEG_PATH=(.+)$")
if ($m.Success) { $ffmpegCfg = $m.Groups[1].Value.Trim() }
if (-not (Get-Command $ffmpegCfg -ErrorAction SilentlyContinue)) {
    Write-Warning "FFmpeg not found ('$ffmpegCfg'). Install it:  winget install Gyan.FFmpeg   (then reopen the terminal) or set FFMPEG_PATH in .env"
} else { Write-Host "FFmpeg: OK" -ForegroundColor Green }

try {
    $tags = Invoke-RestMethod -Uri "http://localhost:11434/api/tags" -TimeoutSec 3
    Write-Host ("Ollama: OK ({0} model(s) installed)" -f $tags.models.Count) -ForegroundColor Green
    if ($tags.models.Count -eq 0) { Write-Warning "No Ollama models yet. Run:  ollama pull qwen2.5:7b-instruct" }
} catch {
    Write-Warning "Ollama is not reachable at http://localhost:11434. Install from https://ollama.com, then run: ollama pull qwen2.5:7b-instruct"
}

# 5. Database migrations + server ---------------------------------------------
& $py -m alembic upgrade head
if ($LASTEXITCODE -ne 0) { throw "Database migration failed" }

Write-Host "`nClipForge running at http://localhost:$Port  (Ctrl+C to stop)`n" -ForegroundColor Cyan
& $py -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port $Port
