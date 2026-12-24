$ErrorActionPreference = "Stop"

$labguardRoot = Split-Path -Parent $PSScriptRoot
$labguardPython = Join-Path $labguardRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $labguardPython)) {
    throw "Virtual environment not found. Create .venv and install the project first."
}

if (-not $env:LABGUARD_DB_PATH) {
    $env:LABGUARD_DB_PATH = Join-Path $labguardRoot "data\labguard.sqlite3"
}

Set-Location -LiteralPath $labguardRoot
& $labguardPython -m uvicorn labguard.api:app --host 127.0.0.1 --port 8000

