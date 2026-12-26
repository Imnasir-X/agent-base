# Start agent-base on Windows: UTF-8 text, the project's virtual environment, a pre-flight check, then the server.
#   .\start.ps1 --apps              practice mode: local Shop and Webmail, no real sites
#   .\start.ps1 --headed            real sites (set HARNESS_ALLOW_DOMAINS first), browser window visible
#   .\start.ps1 --lan               let a phone on the same Wi-Fi connect
# Every argument goes to "python -m server". See docs/WINDOWS.md.
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot
$env:PYTHONUTF8 = "1"    # Bangla text in logs and files: not the Windows code page
$venv = Join-Path $PSScriptRoot ".venv\Scripts\Activate.ps1"
if (Test-Path $venv) { . $venv }
python -m doctor
if ($LASTEXITCODE -ne 0) {
    Write-Host "Fix the problems above, then run .\start.ps1 again."
    exit 1
}
python -m server @args
