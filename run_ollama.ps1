param(
    [string]$Fixture = "home.html",
    [string]$Task = "Click About",
    [int]$MaxSteps = 5
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$ollamaCommand = Get-Command ollama -ErrorAction SilentlyContinue
$ollama = if ($null -ne $ollamaCommand) { $ollamaCommand.Source } else { $null }
if (-not $ollama) {
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"),
        (Join-Path $env:ProgramFiles "Ollama\ollama.exe")
    )
    $ollama = $candidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
}
if (-not $ollama) {
    throw "Ollama was not found. Install Ollama, then open a new PowerShell window."
}

$url = "http://127.0.0.1:11434"
$model = "qwen3-vl:4b"
try {
    Invoke-RestMethod -Uri "$url/api/version" -TimeoutSec 5 | Out-Null
} catch {
    throw "Ollama is not serving at $url. Start it with 'ollama serve' in another PowerShell window."
}
$installedModels = (& $ollama list 2>&1 | Out-String)
if ($LASTEXITCODE -ne 0) {
    throw "Could not list Ollama models: $installedModels"
}
if ($installedModels -notmatch [regex]::Escape($model)) {
    throw "Model $model is not installed. Run 'ollama pull $model' first."
}

$oldModel = $env:HARNESS_MODEL
$oldOllamaModel = $env:OLLAMA_MODEL
$oldOllamaUrl = $env:OLLAMA_URL
try {
    $env:HARNESS_MODEL = "ollama"
    $env:OLLAMA_MODEL = $model
    $env:OLLAMA_URL = $url
    & python (Join-Path $root "main.py") --fixture $Fixture --task $Task --max-steps $MaxSteps
    if ($LASTEXITCODE -ne 0) {
        throw "Agent exited with code $LASTEXITCODE."
    }
} finally {
    $env:HARNESS_MODEL = $oldModel
    $env:OLLAMA_MODEL = $oldOllamaModel
    $env:OLLAMA_URL = $oldOllamaUrl
}
