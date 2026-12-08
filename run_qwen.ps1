param(
    [string]$Fixture = "home.html",
    [string]$Task = "Click About",
    [int]$MaxSteps = 5
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$server = Join-Path $root "models\llama-b12977\llama-server.exe"
$model = Join-Path $root "models\Qwen3-VL-2B-Instruct-GGUF\Qwen3VL-2B-Instruct-Q4_K_M.gguf"
$mmproj = Join-Path $root "models\Qwen3-VL-2B-Instruct-GGUF\mmproj-Qwen3VL-2B-Instruct-Q8_0.gguf"
$url = "http://127.0.0.1:8088"
$port = 8088
$ownedServer = $null
$oldModel = $env:HARNESS_MODEL
$oldUrl = $env:QWEN_URL

try {
foreach ($path in @($server, $model, $mmproj)) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Required Qwen runtime file is missing: $path"
    }
}

$client = New-Object System.Net.Sockets.TcpClient
try {
    $client.Connect("127.0.0.1", $port)
    $serverAlreadyListening = $true
} catch {
    $serverAlreadyListening = $false
} finally {
    $client.Dispose()
}

if ($serverAlreadyListening) {
    try {
        $health = Invoke-WebRequest -UseBasicParsing -Uri "$url/health" -TimeoutSec 5
        if ($health.StatusCode -ne 200) {
            throw "Health endpoint returned HTTP $($health.StatusCode)."
        }
    } catch {
        throw "Port $port is already in use, but no healthy Qwen server responded at $url."
    }
    Write-Host "Using the Qwen server already running at $url"
} else {
    $stdout = Join-Path $root "logs\qwen-server.stdout.txt"
    $stderr = Join-Path $root "logs\qwen-server.stderr.txt"
    $arguments = @(
        "-m", "`"$model`"",
        "--mmproj", "`"$mmproj`"",
        "--host", "127.0.0.1",
        "--port", "$port",
        "--ctx-size", "4096",
        "--n-gpu-layers", "0",
        "--no-webui"
    )
    $ownedServer = Start-Process -FilePath $server -ArgumentList $arguments -PassThru `
        -WindowStyle Hidden -RedirectStandardOutput $stdout -RedirectStandardError $stderr
    Write-Host "Starting local Qwen CPU server; first startup may take several minutes."
    $healthy = $false
    for ($attempt = 0; $attempt -lt 180; $attempt++) {
        Start-Sleep -Seconds 2
        if ($ownedServer.HasExited) {
            throw "llama-server exited with code $($ownedServer.ExitCode). Check $stderr"
        }
        try {
            $health = Invoke-WebRequest -UseBasicParsing -Uri "$url/health" -TimeoutSec 3
            if ($health.StatusCode -eq 200) {
                $healthy = $true
                break
            }
        } catch {
        }
    }
    if (-not $healthy) {
        throw "Qwen server did not become healthy within 360 seconds. Check $stderr"
    }
}

    $env:HARNESS_MODEL = "qwen"
    $env:QWEN_URL = $url
    & python (Join-Path $root "main.py") --fixture $Fixture --task $Task --max-steps $MaxSteps
    if ($LASTEXITCODE -ne 0) {
        throw "Agent exited with code $LASTEXITCODE."
    }
} finally {
    $env:HARNESS_MODEL = $oldModel
    $env:QWEN_URL = $oldUrl
    if ($null -ne $ownedServer -and -not $ownedServer.HasExited) {
        Stop-Process -Id $ownedServer.Id -Force
    }
}
