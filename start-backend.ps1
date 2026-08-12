$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$EnvFile = Join-Path $Root ".env"

if (-not (Test-Path $EnvFile)) {
    throw "Missing .env. Copy .env.example to .env and add OPENAI_API_KEY."
}

Get-Content $EnvFile | ForEach-Object {
    $Line = $_.Trim()
    if ($Line -and -not $Line.StartsWith("#") -and $Line.Contains("=")) {
        $Name, $Value = $Line.Split("=", 2)
        [Environment]::SetEnvironmentVariable($Name.Trim(), $Value.Trim(), "Process")
    }
}

if (-not $env:OPENAI_API_KEY) {
    throw "OPENAI_API_KEY is empty in .env."
}

Set-Location $Root
& (Join-Path $Root ".venv\Scripts\python.exe") -m autograf.api.server

