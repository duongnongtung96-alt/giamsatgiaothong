# Task A: Auto-start Traffic AI Waitress (127.0.0.1:5000) in logged-on user context
$ErrorActionPreference = "Continue"

$ProjectRoot = "D:\ADMIN\Documents\Giamsatgiaothong"
$VenvPython  = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$LogDir      = Join-Path $ProjectRoot "runtime_tmp\autostart\logs"
$LogFile     = Join-Path $LogDir "waitress.log"

New-Item -ItemType Directory -Path $LogDir -Force | Out-Null

function Write-Log([string]$Message) {
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Add-Content -Path $LogFile -Value "[$ts] $Message" -Encoding UTF8
}

# 1. Duplicate-process guard
$existingProc = Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like "*wsgi_server.py*" }
$portListening = Get-NetTCPConnection -LocalPort 5000 -State Listen -ErrorAction SilentlyContinue
if ($existingProc -or $portListening) {
    Write-Log "Waitress already running on 127.0.0.1:5000; skipping duplicate launch."
    exit 0
}

if (-not (Test-Path $VenvPython)) {
    Write-Log "ERROR: Virtualenv Python not found at $VenvPython"
    exit 1
}

# 2. Load TRAFFIC_AI_SECRET_KEY from Windows User environment (never log secret value)
$userSecret = [Environment]::GetEnvironmentVariable("TRAFFIC_AI_SECRET_KEY", "User")
if ([string]::IsNullOrWhiteSpace($userSecret)) {
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $userSecret = ([System.BitConverter]::ToString($bytes) -replace '-', '').ToLowerInvariant()
    Write-Log "INFO: Generated ephemeral runtime secret (set User env TRAFFIC_AI_SECRET_KEY for persistent sessions)."
}
$env:TRAFFIC_AI_SECRET_KEY    = $userSecret
$env:TRAFFIC_AI_COOKIE_SECURE = "1"
$env:TRAFFIC_AI_HOST          = "127.0.0.1"
$env:TRAFFIC_AI_PORT          = "5000"
$env:TRAFFIC_AI_THREADS       = "8"
$env:TRAFFIC_AI_MAX_UPLOAD_MB = "100"

Set-Location $ProjectRoot
Write-Log "Starting Waitress production server on http://127.0.0.1:5000 (threads=8, max_upload=100MB, cookie_secure=1)..."

& $VenvPython "wsgi_server.py" 2>&1 | ForEach-Object {
    Add-Content -Path $LogFile -Value ([string]$_) -Encoding UTF8
}
$exitCode = $LASTEXITCODE
Write-Log "Waitress exited with code $exitCode."
exit $exitCode
