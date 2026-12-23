#Requires -Version 7.4
#Requires -PSEdition Core
param(
    [switch]$OfflineMaven,
    [switch]$Rebuild
)

. "$PSScriptRoot/LocalDev.ps1"
. "$PSScriptRoot/SigningKeys.ps1"
. "$PSScriptRoot/Provision.ps1"
. "$PSScriptRoot/Applications.ps1"

$lock = Enter-LocalRun
$started = [Collections.Generic.List[string]]::new()
try {
    Assert-LocalDocker
    Assert-AppTools
    Assert-AppPorts
    $config = Initialize-LocalInfrastructure
    $aiPython = Get-AiPython
    Install-AngularDependencies
    if (-not ((Get-ManagedProcess portal) -and (Get-ManagedProcess dashboard))) {
        Build-SharedAngular -Rebuild:$Rebuild
    }

    $geminiEnabled = Test-Truthy $config['GEMINI_ENABLED'] $false
    $geminiKey = [string]$config['GEMINI_API_KEY']
    if ($geminiEnabled -and ([string]::IsNullOrWhiteSpace($geminiKey) -or $geminiKey -like 'replace-*')) {
        Write-Warning 'GEMINI_ENABLED=true in .env, but GEMINI_API_KEY is empty or placeholder. Local EfficientNet classification and manual municipal review will still work while Gemini severity/duplicate comparison falls back safely.'
    }
    if (-not ($config['AI_MINIO_ACCESS_KEY'] -and $config['AI_MINIO_SECRET_KEY'])) {
        Write-Warning 'AI_MINIO_ACCESS_KEY / AI_MINIO_SECRET_KEY are not set in .env; AI processes will temporarily reuse REPORT_PHOTO_ACCESS_KEY. Configure dedicated read-only AI MinIO credentials in .env for least privilege.'
    }

    foreach ($name in $Apps.Keys) {
        if (-not (Get-ManagedProcess $name)) {
            if ($name -in @('portal', 'dashboard')) {
                $directory = Join-Path $Root 'frontend'
                $cli = Join-Path $directory 'node_modules/@angular/cli/bin/ng.js'
                Start-ManagedApp $name $Node @("`"$cli`"", 'serve', $name, '--host', '127.0.0.1', '--port', "$($Apps[$name])") $directory @{}
                $started.Add($name)
            } elseif ($name -eq 'ai-service') {
                $directory = Join-Path $Root 'ai-service'
                $aiEnv = Get-AppEnvironment 'ai-service' $config
                Start-ManagedApp 'ai-service' $aiPython @('-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', "$($Apps['ai-service'])") $directory $aiEnv
                $started.Add($name)
            } elseif ($name -eq 'ai-worker') {
                $aiSnap = Get-AiStatusSnapshot $config
                if (-not $aiSnap.modelReady) {
                    Write-Warning "Skipping ai-worker startup because EfficientNet model is not loaded ($($aiSnap.modelDetail)). Configure AI_MODEL_DIR in .env and run Restart.ps1."
                    continue
                }
                $directory = Join-Path $Root 'ai-service'
                $workerEnv = Get-AppEnvironment 'ai-worker' $config
                Start-ManagedApp 'ai-worker' $aiPython @('-m', 'app.worker') $directory $workerEnv
                $started.Add($name)
            } else {
                $directory = Join-Path $Root "backend/$name"
                $jar = Build-BackendApp $name $directory -Offline:$OfflineMaven -Rebuild:$Rebuild
                Start-ManagedApp $name $Java @('-jar', "`"$jar`"") $directory (Get-AppEnvironment $name $config)
                $started.Add($name)
            }
        }
        Wait-AppReady $name $config
    }
    Wait-Discovery
    $aiFinal = Get-AiStatusSnapshot $config
    Write-Host ''
    Write-Host 'CivicSignal local environment is ready:'
    Write-Host '  Citizen Portal       : http://localhost:4200'
    Write-Host '  Municipal Dashboard  : http://localhost:4201'
    Write-Host '  API Gateway          : http://localhost:8080/api'
    Write-Host '  Eureka Discovery     : http://localhost:8761'
    Write-Host '  AI FastAPI Service   : http://localhost:8002/ai/ready'
    Write-Host '  RabbitMQ Management  : http://localhost:15672'
    Write-Host '  MinIO Console        : http://localhost:9001'
    Write-Host '  Mailpit Web UI       : http://localhost:8025'
    Write-Host "  AI Readiness         : service=$($aiFinal.serviceHealthy) | model=$($aiFinal.modelReady) ($($aiFinal.modelVersion ?? 'unloaded')) | workerReady=$($aiFinal.workerReady) (queue=$($aiFinal.workerQueue)) | gemini=$($aiFinal.geminiAvailable) ($($aiFinal.geminiModel ?? 'disabled'), mode=$($aiFinal.externalProcessingMode))"
} catch {
    $started.Reverse()
    foreach ($name in $started) {
        try { Stop-ManagedApp $name } catch { Write-Warning "Could not stop $name. Run Stop.ps1 again and check its logs." }
    }
    throw
} finally {
    $lock.Dispose()
}
