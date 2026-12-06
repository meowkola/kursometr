param(
    [string]$LegacyDir = (Join-Path (Split-Path -Parent $PSScriptRoot) 'finance_daily_bot'),
    [int]$Port = 8786,
    [int]$TunnelPort = 18786
)
$ErrorActionPreference = 'Stop'

function Test-LocalEndpoint([string]$url) {
    try { return (Invoke-RestMethod -Uri $url -TimeoutSec 3).ok -eq $true }
    catch { return $false }
}

$upstreamHealth = "http://127.0.0.1:$TunnelPort/health"
$tunnel = $null
Push-Location $PSScriptRoot
try {
    if (Test-LocalEndpoint "http://127.0.0.1:$Port/health") {
        Write-Host "Dashboard is already running at http://127.0.0.1:$Port"
        return
    }
    $env:LEGACY_ENV_FILE = (Resolve-Path -LiteralPath (Join-Path $LegacyDir '.env')).Path
    $config = Get-Content -LiteralPath (Join-Path $LegacyDir 'deploy-state.json') -Raw | ConvertFrom-Json
    $target = $config.server
    $key = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($target.key_path)
    if (-not ($target.host -and $target.user -and $target.port -and $config.service.host_port -and (Test-Path -LiteralPath $key -PathType Leaf))) {
        throw 'Check host, SSH user, port and key in the existing deploy-state.json.'
    }
    if (-not (Test-LocalEndpoint $upstreamHealth)) {
        $sshOptions = @('-N','-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
            '-o','ExitOnForwardFailure=yes','-o','ConnectTimeout=8','-o','ServerAliveInterval=45',
            '-i',('"' + $key + '"'),'-p',"$($target.port)",'-L',
            "127.0.0.1:${TunnelPort}:127.0.0.1:$($config.service.host_port)","$($target.user)@$($target.host)")
        $tunnel = Start-Process ssh -ArgumentList $sshOptions -PassThru -WindowStyle Hidden
        for ($i=0; $i -lt 12; $i++) {
            if ($tunnel.HasExited) { throw 'SSH tunnel failed. Check the existing SSH configuration.' }
            if (Test-LocalEndpoint $upstreamHealth) { break }
            Start-Sleep -Milliseconds 500
        }
        if (-not (Test-LocalEndpoint $upstreamHealth)) { throw 'Existing rates service is unavailable.' }
    }
    $env:RATES_API_URL = "http://127.0.0.1:$TunnelPort"
    python -m uvicorn app:app --host 127.0.0.1 --port $Port --workers 1
} finally {
    if ($null -ne $tunnel -and -not $tunnel.HasExited) { $tunnel.Kill() }
    Pop-Location
}
