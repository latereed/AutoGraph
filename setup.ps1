$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw "Python 3.11 or newer is required."
}
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    throw "Node.js 20 or newer is required."
}

if (-not (Test-Path (Join-Path $Root ".venv"))) {
    python -m venv (Join-Path $Root ".venv")
}

& (Join-Path $Root ".venv\Scripts\python.exe") -m pip install --upgrade pip
& (Join-Path $Root ".venv\Scripts\python.exe") -m pip install -e $Root

Push-Location (Join-Path $Root "apps\web")
try {
    npm ci
} finally {
    Pop-Location
}

if (-not (Test-Path (Join-Path $Root ".env"))) {
    Copy-Item (Join-Path $Root ".env.example") (Join-Path $Root ".env")
}

Write-Host "Setup complete. Add your API key to .env, then start the backend and frontend."

