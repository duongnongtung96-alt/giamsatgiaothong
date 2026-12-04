# Task B: Auto-start Cloudflare Quick Tunnel pointing to http://127.0.0.1:5000
$ErrorActionPreference = "Continue"

$ProjectRoot = "D:\ADMIN\Documents\Giamsatgiaothong"
$Cloudflared = "C:\Program Files (x86)\cloudflared\cloudflared.exe"
$LogDir      = Join-Path $ProjectRoot "runtime_tmp\autostart\logs"
$LogFile     = Join-Path $LogDir "quick_tunnel.log"
$UrlFile     = Join-Path $LogDir "current_public_url.txt"
$TargetUrl   = "http://127.0.0.1:5000"

New-Item -ItemType Directory -Path $LogDir -Force | Out-Null

function Write-Log([string]$Message) {
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Add-Content -Path $LogFile -Value "[$ts] $Message" -Encoding UTF8
}

# 1. Duplicate-process guard
$existingTunnel = Get-CimInstance Win32_Process -Filter "Name='cloudflared.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like "*--url*127.0.0.1:5000*" }
if ($existingTunnel) {
    Write-Log "Quick Tunnel already running for $TargetUrl; skipping duplicate launch."
    exit 0
}

if (-not (Test-Path $Cloudflared)) {
    Write-Log "ERROR: cloudflared not found at $Cloudflared"
    exit 1
}

# 2. Wait until Waitress backend returns HTTP 200 on http://127.0.0.1:5000/ (max 60s)
$ready = $false
$deadline = (Get-Date).AddSeconds(60)
Write-Log "Waiting for Waitress backend at $TargetUrl/ ..."
while ((Get-Date) -lt $deadline) {
    try {
        $resp = Invoke-WebRequest -Uri "$TargetUrl/" -UseBasicParsing -TimeoutSec 4 -ErrorAction Stop
        if ($resp.StatusCode -eq 200) {
            $ready = $true
            break
        }
    } catch {
        Start-Sleep -Seconds 2
    }
}

if (-not $ready) {
    Write-Log "ERROR: Waitress backend did not respond HTTP 200 within 60 seconds; aborting Quick Tunnel start."
    exit 1
}

Write-Log "Waitress backend is ready (HTTP 200). Launching Cloudflare Quick Tunnel..."
$urlPattern = [regex]"https://[a-z0-9-]+\.trycloudflare\.com"
$backoffSeconds = @(10, 20, 30, 45)
$maxAttempts = 5

for ($attempt = 1; $attempt -le $maxAttempts; $attempt++) {
    Set-Content -Path $UrlFile -Value "CONNECTING (attempt $attempt/$maxAttempts)..." -Encoding UTF8

    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $Cloudflared
    $psi.Arguments = "tunnel --url $TargetUrl"
    $psi.WorkingDirectory = $ProjectRoot
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.CreateNoWindow = $true

    $proc = New-Object System.Diagnostics.Process
    $proc.StartInfo = $psi
    [void]$proc.Start()

    $capturedUrl = $null
    while (-not $proc.StandardError.EndOfStream) {
        $line = $proc.StandardError.ReadLine()
        if ($null -ne $line) {
            Add-Content -Path $LogFile -Value $line -Encoding UTF8
            if (-not $capturedUrl) {
                $m = $urlPattern.Match($line)
                if ($m.Success) {
                    $capturedUrl = $m.Value
                    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
                    Set-Content -Path $UrlFile -Value "$capturedUrl`r`nUpdated: $ts" -Encoding UTF8
                    Write-Log "PUBLIC_URL_READY: $capturedUrl"
                }
            }
        }
    }

    $proc.WaitForExit()
    $code = $proc.ExitCode
    Write-Log "Quick Tunnel attempt $attempt exited with code $code."
    if ($code -eq 0 -or $capturedUrl) {
        exit $code
    }
    if ($attempt -lt $maxAttempts) {
        $waitSec = $backoffSeconds[$attempt - 1]
        Write-Log "Transient provisioning failure (e.g. Cloudflare 429/network warmup). Retrying in ${waitSec}s..."
        Start-Sleep -Seconds $waitSec
    }
}

Set-Content -Path $UrlFile -Value "FAILED: Cloudflare Quick Tunnel provisioning unavailable (check quick_tunnel.log)" -Encoding UTF8
exit 1
