#Requires -Version 7.4
#Requires -PSEdition Core
param([switch]$Json)

. "$PSScriptRoot/LocalDev.ps1"
. "$PSScriptRoot/Applications.ps1"

$config = $null
try {
    Assert-LocalDocker
    if (Test-Path -LiteralPath $DotEnv -PathType Leaf) {
        $config = Get-LocalConfiguration
    }
} catch {
    # Status remains non-mutating and diagnostic even if Docker or .env is incomplete.
}

$infra = [ordered]@{}
foreach ($svc in @('postgres', 'rabbitmq', 'minio', 'mailpit')) {
    $containerState = 'stopped'
    try {
        $healthText = (& $Docker @ComposeArgs ps --format '{{.Health}}' $svc 2>$null | Out-String).Trim()
        if ($LASTEXITCODE -eq 0 -and $healthText) { $containerState = $healthText }
        else {
            $running = (& $Docker @ComposeArgs ps --status running --services 2>$null) -contains $svc
            if ($running) { $containerState = 'running' }
        }
    } catch { $containerState = 'unavailable' }
    $infra[$svc] = $containerState
}

$eurekaRegistered = @()
try {
    $registry = Invoke-RestMethod 'http://127.0.0.1:8761/eureka/apps' -Headers @{ Accept = 'application/json' } -TimeoutSec 3 -NoProxy
    $eurekaRegistered = @($registry.applications.application | Where-Object {
        @($_.instance | Where-Object status -eq 'UP').Count -gt 0
    } | Select-Object -ExpandProperty name)
} catch { }

$services = [ordered]@{}
foreach ($name in @('eureka-server', 'workflow-service', 'auth-service', 'report-service', 'notification-service', 'api-gateway')) {
    $port = [int]$Apps[$name]
    $proc = Get-ManagedProcess $name
    $healthy = $false
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:${port}/actuator/health" -TimeoutSec 3 -NoProxy
        $content = if ($r.Content -is [byte[]]) { [Text.Encoding]::UTF8.GetString($r.Content) } else { [string]$r.Content }
        $healthy = (($content | ConvertFrom-Json).status -eq 'UP')
    } catch { }
    $services[$name] = [pscustomobject]@{
        port = $port
        managed = [bool]$proc
        pid = if ($proc) { $proc.Id } else { $null }
        healthy = $healthy
        eurekaUp = if ($name -eq 'eureka-server') { $healthy } else { $eurekaRegistered -contains $name }
    }
}

$frontends = [ordered]@{}
foreach ($name in @('portal', 'dashboard')) {
    $port = [int]$Apps[$name]
    $proc = Get-ManagedProcess $name
    $healthy = $false
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:${port}/" -TimeoutSec 3 -NoProxy
        $healthy = ($r.StatusCode -eq 200)
    } catch { }
    $frontends[$name] = [pscustomobject]@{
        port = $port
        url = "http://localhost:$port"
        managed = [bool]$proc
        pid = if ($proc) { $proc.Id } else { $null }
        healthy = $healthy
    }
}

$ai = Get-AiStatusSnapshot $config

$allHealthy = (
    @($infra.Values | Where-Object { $_ -ne 'healthy' }).Count -eq 0 -and
    @($services.Values | Where-Object { -not ($_.healthy -and $_.eurekaUp) }).Count -eq 0 -and
    @($frontends.Values | Where-Object { -not $_.healthy }).Count -eq 0 -and
    $ai.pipelineReady
)

$report = [pscustomobject]@{
    healthy = $allHealthy
    urls = [ordered]@{
        portal = 'http://localhost:4200'
        dashboard = 'http://localhost:4201'
        gateway = 'http://localhost:8080/api'
        eureka = 'http://localhost:8761'
        ai = 'http://localhost:8002'
        rabbitmqManagement = 'http://localhost:15672'
        minioConsole = 'http://localhost:9001'
        mailpit = 'http://localhost:8025'
    }
    infrastructure = $infra
    backend = $services
    frontend = $frontends
    ai = $ai
}

if ($Json) {
    $report | ConvertTo-Json -Depth 6
} else {
    Write-Host '=== CivicSignal Local Environment Status ==='
    Write-Host "Overall          : $(if ($allHealthy) { 'HEALTHY' } else { 'DEGRADED / STOPPED' })"
    Write-Host ''
    Write-Host 'Infrastructure (Docker Compose):'
    foreach ($k in $infra.Keys) { Write-Host ("  {0,-22} {1}" -f $k, $infra[$k]) }
    Write-Host ''
    Write-Host 'Java Services:'
    foreach ($k in $services.Keys) {
        $s = $services[$k]
        Write-Host ("  {0,-22} port={1,-5} healthy={2,-5} eurekaUp={3,-5} managed={4} (pid={5})" -f $k, $s.port, $s.healthy, $s.eurekaUp, $s.managed, ($s.pid ?? '-'))
    }
    Write-Host ''
    Write-Host 'AI Stack:'
    Write-Host ("  {0,-22} port=8002  healthy={1,-5} managed={2} (pid={3})" -f 'ai-service (FastAPI)', $ai.serviceHealthy, $ai.serviceManaged, ($ai.servicePid ?? '-'))
    Write-Host ("  {0,-22} ready={1,-5} version={2} checksumsVerified={3}" -f 'EfficientNet ONNX', $ai.modelReady, ($ai.modelVersion ?? 'unloaded'), $ai.checksumsVerified)
    Write-Host ("  {0,-22} available={1,-5} model={2} duplicateGemini={3} mode={4} (envEnabled={5}, keySet={6})" -f 'Gemini Provider', $ai.geminiAvailable, ($ai.geminiModel ?? 'disabled'), $ai.duplicateGeminiEnabled, ($ai.externalProcessingMode ?? 'MANUAL_APPROVAL'), ($ai.geminiEnabledInEnv ?? '-'), ($ai.geminiKeyConfigured ?? '-'))
    Write-Host ("  {0,-22} ready={1,-5} running={2,-5} queueDeclared={3,-5} pending={4} pid={5} queue={6}" -f 'ai-worker (RabbitMQ)', $ai.workerReady, $ai.workerManaged, ($ai.workerQueueDeclared ?? '-'), ($ai.workerMessagesReady ?? '-'), ($ai.workerPid ?? '-'), $ai.workerQueue)
    Write-Host ("  {0,-22} ready={1}" -f 'AI Async Pipeline', $ai.pipelineReady)
    if ($ai.warnings -and $ai.warnings.Count -gt 0) {
        Write-Host '  Configuration notes:'
        foreach ($w in $ai.warnings) { Write-Host "    - $w" }
    }
    Write-Host ''
    Write-Host 'Frontend Applications:'
    foreach ($k in $frontends.Keys) {
        $f = $frontends[$k]
        Write-Host ("  {0,-22} {1,-24} healthy={2,-5} managed={3} (pid={4})" -f $k, $f.url, $f.healthy, $f.managed, ($f.pid ?? '-'))
    }
}

if (-not $allHealthy) { exit 1 }
