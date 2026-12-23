function Get-ManagedProcess([string]$Name) {
    $recordPath = Join-Path $State "$Name.pid.json"
    if (-not (Test-Path -LiteralPath $recordPath)) { return }
    $record = Get-Content -LiteralPath $recordPath -Raw | ConvertFrom-Json
    $process = Get-Process -Id $record.id -ErrorAction SilentlyContinue
    if ($process -and $process.StartTime.ToUniversalTime().Ticks.ToString() -eq $record.started -and
        $process.ProcessName -eq $record.executable) { return $process }
    Remove-Item -LiteralPath $recordPath -ErrorAction SilentlyContinue
}

function Stop-ManagedApp([string]$Name) {
    $process = Get-ManagedProcess $Name
    if ($process) {
        try {
            $process.Kill($true)
            if (-not $process.WaitForExit(10000)) { throw "$Name did not exit after 10 seconds." }
        } catch {
            if (-not $process.HasExited) { throw }
        }
        Remove-Item -LiteralPath (Join-Path $State "$Name.pid.json") -ErrorAction SilentlyContinue
        Write-Host "Stopped $Name."
    }
}

function Assert-AppPorts {
    $conflicts = [Collections.Generic.List[string]]::new()
    foreach ($name in $Apps.Keys) {
        $port = [int]$Apps[$name]
        if ($port -le 0) { continue }
        if (Get-ManagedProcess $name) { continue }
        $listeners = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
        if ($listeners.Count -gt 0) {
            $ownerPid = $listeners[0].OwningProcess
            $procName = try { (Get-Process -Id $ownerPid -ErrorAction Stop).ProcessName } catch { 'unknown' }
            $conflicts.Add("Port $port for $name is already in use by unmanaged process '$procName' (PID $ownerPid).")
        }
    }
    if ($conflicts.Count -gt 0) {
        $details = ($conflicts -join "`n  - ")
        throw "Port conflict(s) detected. CivicSignal will not terminate unrelated processes:`n  - $details`nStop the conflicting process(es) from their original terminal, then retry."
    }
}

function Get-AppEnvironment([string]$Name, $Config) {
    if ($Name -in @('ai-service', 'ai-worker')) {
        $aiDir = Join-Path $Root 'ai-service'
        $values = @{
            PYTHONPATH = $aiDir
            PYTHONUNBUFFERED = '1'
            AI_VERIFY_CHECKSUMS = if ($Config['AI_VERIFY_CHECKSUMS']) { [string]$Config['AI_VERIFY_CHECKSUMS'] } else { 'true' }
            AI_FAIL_FAST_ON_MISSING_MODEL = if ($Config['AI_FAIL_FAST_ON_MISSING_MODEL']) { [string]$Config['AI_FAIL_FAST_ON_MISSING_MODEL'] } else { 'false' }
            AI_ORT_INTRA_OP_THREADS = if ($Config['AI_ORT_INTRA_OP_THREADS']) { [string]$Config['AI_ORT_INTRA_OP_THREADS'] } else { '2' }
            AI_ORT_INTER_OP_THREADS = if ($Config['AI_ORT_INTER_OP_THREADS']) { [string]$Config['AI_ORT_INTER_OP_THREADS'] } else { '1' }
            AI_MINIO_ENABLED = if ($Config['AI_MINIO_ENABLED']) { [string]$Config['AI_MINIO_ENABLED'] } else { 'true' }
            AI_MINIO_ENDPOINT = if ($Config['AI_MINIO_ENDPOINT']) { [string]$Config['AI_MINIO_ENDPOINT'] } elseif ($Config['REPORT_PHOTO_ENDPOINT']) { [string]$Config['REPORT_PHOTO_ENDPOINT'] } else { 'http://127.0.0.1:9000' }
            AI_MINIO_BUCKET = if ($Config['AI_MINIO_BUCKET']) { [string]$Config['AI_MINIO_BUCKET'] } elseif ($Config['REPORT_PHOTO_BUCKET']) { [string]$Config['REPORT_PHOTO_BUCKET'] } else { 'civicsignal-report-photos' }
            AI_MINIO_REGION = if ($Config['AI_MINIO_REGION']) { [string]$Config['AI_MINIO_REGION'] } elseif ($Config['REPORT_PHOTO_REGION']) { [string]$Config['REPORT_PHOTO_REGION'] } else { 'us-east-1' }
            GEMINI_ENABLED = if ($Config['GEMINI_ENABLED']) { [string]$Config['GEMINI_ENABLED'] } else { 'false' }
            GEMINI_MODEL = if ($Config['GEMINI_MODEL']) { [string]$Config['GEMINI_MODEL'] } else { 'gemini-3.5-flash-lite' }
            GEMINI_TIMEOUT_SECONDS = if ($Config['GEMINI_TIMEOUT_SECONDS']) { [string]$Config['GEMINI_TIMEOUT_SECONDS'] } else { '20' }
            GEMINI_MAX_RETRIES = if ($Config['GEMINI_MAX_RETRIES']) { [string]$Config['GEMINI_MAX_RETRIES'] } else { '2' }
            AI_EXTERNAL_PROCESSING_MODE = if ($Config['AI_EXTERNAL_PROCESSING_MODE']) { [string]$Config['AI_EXTERNAL_PROCESSING_MODE'] } else { 'MANUAL_APPROVAL' }
            AI_COST_ALLOW_DEMO_FALLBACK = if ($Config['AI_COST_ALLOW_DEMO_FALLBACK']) { [string]$Config['AI_COST_ALLOW_DEMO_FALLBACK'] } else { 'true' }
            DUPLICATE_DETECTION_ENABLED = if ($Config['DUPLICATE_DETECTION_ENABLED']) { [string]$Config['DUPLICATE_DETECTION_ENABLED'] } else { 'true' }
            DUPLICATE_GEMINI_ENABLED = if ($Config['DUPLICATE_GEMINI_ENABLED']) { [string]$Config['DUPLICATE_GEMINI_ENABLED'] } else { 'false' }
            DUPLICATE_RADIUS_METERS = if ($Config['DUPLICATE_RADIUS_METERS']) { [string]$Config['DUPLICATE_RADIUS_METERS'] } else { '100' }
            DUPLICATE_TIME_WINDOW_DAYS = if ($Config['DUPLICATE_TIME_WINDOW_DAYS']) { [string]$Config['DUPLICATE_TIME_WINDOW_DAYS'] } else { '30' }
            DUPLICATE_MAX_CANDIDATES = if ($Config['DUPLICATE_MAX_CANDIDATES']) { [string]$Config['DUPLICATE_MAX_CANDIDATES'] } else { '3' }
            AI_REPORT_URL = if ($Config['AI_REPORT_URL']) { [string]$Config['AI_REPORT_URL'] } else { 'http://127.0.0.1:8082' }
            AI_WORKFLOW_URL = if ($Config['AI_WORKFLOW_URL']) { [string]$Config['AI_WORKFLOW_URL'] } else { 'http://127.0.0.1:8083' }
            AI_WORKLOAD_PRIVATE_JWK_FILE = [string]$Config['AI_WORKLOAD_PRIVATE_JWK_FILE']
        }
        if ($Config['AI_MODEL_DIR']) { $values['AI_MODEL_DIR'] = [string]$Config['AI_MODEL_DIR'] }
        if ($Config['AI_COST_CATALOG_PATH']) { $values['AI_COST_CATALOG_PATH'] = [string]$Config['AI_COST_CATALOG_PATH'] }
        # Pass GEMINI_API_KEY exclusively to server-side AI processes; never log or forward to Java/Angular.
        if ($Config['GEMINI_API_KEY']) { $values['GEMINI_API_KEY'] = [string]$Config['GEMINI_API_KEY'] }

        if ($Config['AI_MINIO_ACCESS_KEY'] -and $Config['AI_MINIO_SECRET_KEY']) {
            $values['AI_MINIO_ACCESS_KEY'] = [string]$Config['AI_MINIO_ACCESS_KEY']
            $values['AI_MINIO_SECRET_KEY'] = [string]$Config['AI_MINIO_SECRET_KEY']
        } else {
            $values['AI_MINIO_ACCESS_KEY'] = [string]$Config['REPORT_PHOTO_ACCESS_KEY']
            $values['AI_MINIO_SECRET_KEY'] = [string]$Config['REPORT_PHOTO_SECRET_KEY']
        }

        if ($Name -eq 'ai-worker') {
            $queue = if ($Config['AI_WORKER_QUEUE']) { [string]$Config['AI_WORKER_QUEUE'] } else { 'civicsignal.ai-analysis.events' }
            $values['AI_RABBITMQ_HOST'] = if ($Config['AI_RABBITMQ_HOST']) { [string]$Config['AI_RABBITMQ_HOST'] } elseif ($Config['RABBITMQ_HOST']) { [string]$Config['RABBITMQ_HOST'] } else { '127.0.0.1' }
            $values['AI_RABBITMQ_PORT'] = if ($Config['AI_RABBITMQ_PORT']) { [string]$Config['AI_RABBITMQ_PORT'] } elseif ($Config['RABBITMQ_PORT']) { [string]$Config['RABBITMQ_PORT'] } else { '5672' }
            $values['AI_RABBITMQ_VHOST'] = if ($Config['AI_RABBITMQ_VHOST']) { [string]$Config['AI_RABBITMQ_VHOST'] } elseif ($Config['RABBITMQ_VHOST']) { [string]$Config['RABBITMQ_VHOST'] } else { '/' }
            $values['AI_RABBITMQ_USER'] = if ($Config['AI_RABBITMQ_USER']) { [string]$Config['AI_RABBITMQ_USER'] } else { [string]$Config['RABBITMQ_USER'] }
            $values['AI_RABBITMQ_PASSWORD'] = if ($Config['AI_RABBITMQ_PASSWORD']) { [string]$Config['AI_RABBITMQ_PASSWORD'] } else { [string]$Config['RABBITMQ_PASSWORD'] }
            $values['AI_WORKER_QUEUE'] = $queue
            if ($Config['AI_WORKER_RETRY_PREFIX']) {
                $values['AI_WORKER_RETRY_PREFIX'] = [string]$Config['AI_WORKER_RETRY_PREFIX']
            } elseif ($queue -eq 'civicsignal.ai-analysis.events') {
                $values['AI_WORKER_RETRY_PREFIX'] = 'ai-analysis'
            }
            $values['AI_WORKER_STATE_DB'] = if ($Config['AI_WORKER_STATE_DB']) { [string]$Config['AI_WORKER_STATE_DB'] } else { (Join-Path $State 'ai-worker.sqlite3') }
            $values['AI_WORKER_ALLOW_EXTERNAL_GEMINI'] = if ($Config['AI_WORKER_ALLOW_EXTERNAL_GEMINI']) { [string]$Config['AI_WORKER_ALLOW_EXTERNAL_GEMINI'] } else { 'false' }
            if ($Config['AI_APPROVED_SYNTHETIC_MANIFEST_FILE']) {
                $values['AI_APPROVED_SYNTHETIC_MANIFEST_FILE'] = [string]$Config['AI_APPROVED_SYNTHETIC_MANIFEST_FILE']
            }
        }
        return $values
    }

    $values = @{
        SERVER_ADDRESS = '127.0.0.1'; SERVER_PORT = "$($Apps[$Name])"
        SERVICE_HOSTNAME = '127.0.0.1'; EUREKA_URL = 'http://127.0.0.1:8761/eureka/'
        AUTH_ELIGIBILITY_PRIVATE_JWK_FILE = $null
        AUTH_ELIGIBILITY_PUBLIC_JWK_FILE = $null
        GEMINI_API_KEY = $null
        AI_WORKLOAD_PRIVATE_JWK_FILE = $null
    }
    $names = @()
    if ($Name -in @('auth-service', 'api-gateway', 'report-service', 'workflow-service', 'notification-service')) {
        $names += 'AUTH_JWT_ISSUER', 'AUTH_JWT_AUDIENCE'
        $values['AUTH_JWKS_URI'] = 'http://127.0.0.1:8081/.well-known/jwks.json'
    }
    if ($Name -in @('auth-service', 'api-gateway')) {
        $values['AUTH_ALLOWED_ORIGINS'] = 'http://localhost:4200,http://localhost:4201,http://127.0.0.1:4200,http://127.0.0.1:4201'
    }
    if ($Name -in @('auth-service', 'report-service', 'workflow-service', 'notification-service')) {
        $prefix = $Name.Split('-')[0].ToUpperInvariant()
        $names += "${prefix}_DB_USER", "${prefix}_DB_PASSWORD", 'DB_HOST', 'DB_PORT'
    }
    if ($Name -in @('report-service', 'workflow-service', 'notification-service')) {
        $values['RABBITMQ_ENABLED'] = 'true'
        $names += 'RABBITMQ_USER', 'RABBITMQ_PASSWORD', 'RABBITMQ_HOST', 'RABBITMQ_PORT', 'RABBITMQ_VHOST'
    }
    switch ($Name) {
        'api-gateway' {
            $values['AI_SERVICE_URL'] = "http://127.0.0.1:$($Apps['ai-service'])"
        }
        'auth-service' {
            # Browser HTTP exception is confined to this loopback Auth child process.
            $values['AUTH_REFRESH_COOKIE_SECURE'] = 'false'
            $values['WORKFLOW_DIRECTORY_ENABLED'] = 'true'
            $values['CIVICSIGNAL_NOTIFICATION_DIRECTORY_ENABLED'] = 'true'
            $values['AUTH_WORKFLOW_URL'] = 'http://127.0.0.1:8083'
            $values['AUTH_EMAIL_ENABLED'] = if (-not [string]::IsNullOrWhiteSpace([string]$Config['AUTH_EMAIL_ENABLED'])) { [string]$Config['AUTH_EMAIL_ENABLED'] } else { 'true' }
            $values['AUTH_PORTAL_BASE_URL'] = if ($Config['AUTH_PORTAL_BASE_URL']) { [string]$Config['AUTH_PORTAL_BASE_URL'] } else { 'http://localhost:4200' }
            $values['AUTH_DASHBOARD_BASE_URL'] = if ($Config['AUTH_DASHBOARD_BASE_URL']) { [string]$Config['AUTH_DASHBOARD_BASE_URL'] } else { 'http://localhost:4201' }
            $values['AUTH_PASSWORD_RESET_EXPIRY_MINUTES'] = if ($Config['AUTH_PASSWORD_RESET_EXPIRY_MINUTES']) { [string]$Config['AUTH_PASSWORD_RESET_EXPIRY_MINUTES'] } else { '30' }
            $values['SMTP_HOST'] = if ($Config['SMTP_HOST']) { [string]$Config['SMTP_HOST'] } else { '127.0.0.1' }
            $values['SMTP_PORT'] = if ($Config['SMTP_PORT']) { [string]$Config['SMTP_PORT'] } else { '1025' }
            $values['SMTP_FROM'] = if ($Config['SMTP_FROM']) { [string]$Config['SMTP_FROM'] } else { 'no-reply@civicsignal.local' }
            $values['SMTP_STARTTLS_REQUIRED'] = if ($Config['SMTP_STARTTLS_REQUIRED']) { [string]$Config['SMTP_STARTTLS_REQUIRED'] } else { 'false' }
            $names += 'AUTH_JWT_PRIVATE_KEY_LOCATION', 'AUTH_JWT_RETIRED_PUBLIC_KEYS',
                'WORKFLOW_DIRECTORY_PUBLIC_JWK_FILE', 'NOTIFICATION_DIRECTORY_PUBLIC_JWK_FILE',
                'AUTH_ELIGIBILITY_PRIVATE_JWK_FILE', 'SMTP_USERNAME', 'SMTP_PASSWORD'
        }
        'report-service' {
            $values['REPORT_PHOTO_ENABLED'] = 'true'
            $values['REPORT_PROJECTION_ENABLED'] = if ($Config['REPORT_PROJECTION_ENABLED']) { [string]$Config['REPORT_PROJECTION_ENABLED'] } else { 'true' }
            $values['CIVICSIGNAL_NOTIFICATION_DIRECTORY_ENABLED'] = 'true'
            $values['CIVICSIGNAL_AI_NEARBY_ENABLED'] = if ($Config['CIVICSIGNAL_AI_NEARBY_ENABLED']) { [string]$Config['CIVICSIGNAL_AI_NEARBY_ENABLED'] } else { 'true' }
            $values['AI_EXTERNAL_PROCESSING_MODE'] = if ($Config['AI_EXTERNAL_PROCESSING_MODE']) { [string]$Config['AI_EXTERNAL_PROCESSING_MODE'] } else { 'MANUAL_APPROVAL' }
            $values['REPORT_AUTH_URL'] = 'http://127.0.0.1:8081'
            $values['REPORT_WORKFLOW_URL'] = 'http://127.0.0.1:8083'
            $names += 'REPORT_PHOTO_ENDPOINT', 'REPORT_PHOTO_BUCKET', 'REPORT_PHOTO_ACCESS_KEY',
                'REPORT_PHOTO_SECRET_KEY', 'REPORT_PHOTO_REGION', 'NOTIFICATION_DIRECTORY_PUBLIC_JWK_FILE',
                'AI_WORKLOAD_PUBLIC_JWK_FILE'
        }
        'workflow-service' {
            $values['WORKFLOW_AUTH_URL'] = 'http://127.0.0.1:8081'
            $values['WORKFLOW_REPORT_URL'] = 'http://127.0.0.1:8082'
            $values['WORKFLOW_ELIGIBILITY_ENABLED'] = 'true'
            $values['CIVICSIGNAL_AI_REASSESSMENT_ENABLED'] = if ($Config['CIVICSIGNAL_AI_REASSESSMENT_ENABLED']) { [string]$Config['CIVICSIGNAL_AI_REASSESSMENT_ENABLED'] } else { 'true' }
            $values['AI_EXTERNAL_PROCESSING_MODE'] = if ($Config['AI_EXTERNAL_PROCESSING_MODE']) { [string]$Config['AI_EXTERNAL_PROCESSING_MODE'] } else { 'MANUAL_APPROVAL' }
            $names += 'WORKFLOW_DIRECTORY_PRIVATE_JWK_FILE', 'AUTH_ELIGIBILITY_PUBLIC_JWK_FILE',
                'AI_WORKLOAD_PUBLIC_JWK_FILE'
        }
        'notification-service' {
            $values['NOTIFICATION_AUTH_URL'] = 'http://127.0.0.1:8081'
            $values['NOTIFICATION_REPORT_URL'] = 'http://127.0.0.1:8082'
            $names += 'NOTIFICATION_DIRECTORY_PRIVATE_JWK_FILE', 'NOTIFICATION_EMAIL_ENABLED',
                'SMTP_HOST', 'SMTP_PORT', 'SMTP_FROM', 'SMTP_USERNAME', 'SMTP_PASSWORD', 'SMTP_STARTTLS_REQUIRED'
        }
    }
    foreach ($name in $names) {
        if ($Config[$name]) { $values[$name] = [string]$Config[$name] }
    }
    $values
}

function Get-BackendSourceHash([string]$Directory) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $items = [Collections.Generic.List[IO.FileInfo]]::new()
        $pom = Get-Item -LiteralPath (Join-Path $Directory 'pom.xml') -ErrorAction SilentlyContinue
        if ($pom) { $items.Add($pom) }
        $srcMain = Join-Path $Directory 'src/main'
        if (Test-Path -LiteralPath $srcMain) {
            foreach ($f in (Get-ChildItem -LiteralPath $srcMain -Recurse -File | Sort-Object FullName)) {
                $items.Add($f)
            }
        }
        $builder = [Text.StringBuilder]::new()
        foreach ($f in $items) {
            $rel = [IO.Path]::GetRelativePath($Directory, $f.FullName).Replace('\', '/')
            $fileHash = (Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash
            [void]$builder.AppendLine("${rel}:${fileHash}")
        }
        $bytes = [Text.Encoding]::UTF8.GetBytes($builder.ToString())
        [Convert]::ToHexString($sha.ComputeHash($bytes)).ToLowerInvariant()
    } finally {
        $sha.Dispose()
    }
}

function Test-BackendJarCurrent([string]$Name, [string]$Directory) {
    $targetDir = Join-Path $Directory 'target'
    if (-not (Test-Path -LiteralPath $targetDir)) { return $null }
    $jars = @(Get-ChildItem -LiteralPath $targetDir -Filter "$Name-*.jar" -File)
    if ($jars.Count -ne 1) { return $null }
    $stampPath = Join-Path $State "$Name-build.sha256"
    if (-not (Test-Path -LiteralPath $stampPath -PathType Leaf)) { return $null }
    $expected = "$(Get-BackendSourceHash $Directory) $((Get-FileHash -LiteralPath $jars[0].FullName -Algorithm SHA256).Hash.ToLowerInvariant())"
    if ([IO.File]::ReadAllText($stampPath).Trim() -eq $expected) {
        return $jars[0].FullName
    }
    $null
}

function Build-BackendApp([string]$Name, [string]$Directory, [switch]$Offline, [switch]$Rebuild) {
    if (-not $Rebuild) {
        $existingJar = Test-BackendJarCurrent $Name $Directory
        if ($existingJar) { return $existingJar }
    }
    $log = Join-Path $State "$Name-build.log"
    $mavenArgs = @('-B', '-ntp', '-DskipTests', 'package')
    if ($Offline) { $mavenArgs = @('-o') + $mavenArgs }
    Push-Location -LiteralPath $Directory
    try {
        & .\mvnw.cmd @mavenArgs *> $log
        if ($LASTEXITCODE) {
            if ($Offline) { throw "$Name packaging failed offline. Retry without -OfflineMaven and check $log." }
            throw "$Name packaging failed. Check $log."
        }
    } finally {
        Pop-Location
    }
    $jars = @(Get-ChildItem -LiteralPath (Join-Path $Directory 'target') -Filter "$Name-*.jar" -File)
    if ($jars.Count -ne 1) { throw "Expected one runnable jar for $Name. Check the module's target directory." }
    $stamp = "$(Get-BackendSourceHash $Directory) $((Get-FileHash -LiteralPath $jars[0].FullName -Algorithm SHA256).Hash.ToLowerInvariant())"
    [IO.File]::WriteAllText((Join-Path $State "$Name-build.sha256"), $stamp)
    $jars[0].FullName
}

function Build-AllBackends([switch]$Offline, [switch]$Rebuild) {
    $built = 0
    $runningSkipped = 0
    foreach ($name in $BackendServices) {
        $directory = Join-Path $Root "backend/$name"
        if (Get-ManagedProcess $name) {
            $runningSkipped++
            continue
        }
        $before = if (-not $Rebuild) { Test-BackendJarCurrent $name $directory } else { $null }
        if (-not $before) {
            Write-Host "Packaging $name via Maven wrapper..."
            $built++
        }
        [void](Build-BackendApp $name $directory -Offline:$Offline -Rebuild:$Rebuild)
    }
    if ($runningSkipped -gt 0) {
        Write-Host "Skipped repackaging $runningSkipped running Java service(s) to avoid Windows JAR locks (use Restart.ps1 -Rebuild to rebuild)."
    }
    if ($built -eq 0 -and $runningSkipped -eq 0) {
        Write-Host 'All six Java service JARs are already up to date.'
    } elseif ($built -gt 0) {
        Write-Host "Prepared $built Java service JAR(s)."
    }
}

function Test-SharedAngularCurrent {
    $frontend = Join-Path $Root 'frontend'
    $distPkg = Join-Path $frontend 'dist/shared/package.json'
    if (-not (Test-Path -LiteralPath $distPkg)) { return $false }
    $distTime = (Get-Item -LiteralPath $distPkg).LastWriteTimeUtc
    foreach ($file in @((Join-Path $frontend 'package.json'), (Join-Path $frontend 'projects/shared/package.json'))) {
        if ((Test-Path -LiteralPath $file) -and (Get-Item -LiteralPath $file).LastWriteTimeUtc -gt $distTime) { return $false }
    }
    $sharedSrc = Join-Path $frontend 'projects/shared/src'
    if (Test-Path -LiteralPath $sharedSrc) {
        $newer = Get-ChildItem -LiteralPath $sharedSrc -Recurse -File | Where-Object { $_.LastWriteTimeUtc -gt $distTime } | Select-Object -First 1
        if ($newer) { return $false }
    }
    $true
}

function Build-SharedAngular([switch]$Rebuild) {
    if (-not $Rebuild -and (Test-SharedAngularCurrent)) { return }
    $frontend = Join-Path $Root 'frontend'
    $cli = Join-Path $frontend 'node_modules/@angular/cli/bin/ng.js'
    $log = Join-Path $State 'angular-shared-build.log'
    Push-Location -LiteralPath $frontend
    try {
        Write-Host 'Building shared Angular library...'
        & $Node $cli build shared *> $log
        if ($LASTEXITCODE) { throw "Shared Angular library build failed. Check $log." }
    } finally {
        Pop-Location
    }
}

function Start-ManagedApp([string]$Name, [string]$Executable, [string[]]$Arguments, [string]$Directory, [hashtable]$Values) {
    $parameters = @{
        FilePath = $Executable
        ArgumentList = $Arguments
        WorkingDirectory = $Directory
        Environment = $Values
        WindowStyle = 'Hidden'
        PassThru = $true
        RedirectStandardOutput = Join-Path $State "$Name.log"
        RedirectStandardError = Join-Path $State "$Name-error.log"
    }
    $process = Start-Process @parameters
    try {
        $record = @{ id = $process.Id; started = $process.StartTime.ToUniversalTime().Ticks.ToString()
            executable = $process.ProcessName }
        [IO.File]::WriteAllText((Join-Path $State "$Name.pid.json"), ($record | ConvertTo-Json))
    } catch {
        if (-not $process.HasExited) { $process.Kill($true) }
        throw
    }
}

function Get-RabbitQueueInfo($Config, [string]$QueueName) {
    if (-not $Config) { return $null }
    $user = [string]$Config['RABBITMQ_USER']
    $pass = [string]$Config['RABBITMQ_PASSWORD']
    if ([string]::IsNullOrWhiteSpace($user) -or [string]::IsNullOrWhiteSpace($pass)) { return $null }
    $vhost = if ($Config['RABBITMQ_VHOST']) { [string]$Config['RABBITMQ_VHOST'] } else { '/' }
    $vhostEsc = [uri]::EscapeDataString($vhost)
    $queueEsc = [uri]::EscapeDataString($QueueName)
    $token = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes("${user}:${pass}"))
    try {
        $resp = Invoke-RestMethod -Uri "http://127.0.0.1:15672/api/queues/$vhostEsc/$queueEsc" `
            -Headers @{ Authorization = "Basic $token" } -TimeoutSec 3 -NoProxy
        return [pscustomobject]@{
            exists = $true
            messagesReady = [int]($resp.messages_ready ?? 0)
            messagesUnacked = [int]($resp.messages_unacknowledged ?? 0)
            consumers = [int]($resp.consumers ?? 0)
        }
    } catch { }
    [pscustomobject]@{ exists = $false; messagesReady = $null; messagesUnacked = $null; consumers = $null }
}

function Get-AiStatusSnapshot($Config = $null) {
    $port = [int]$Apps['ai-service']
    $serviceProc = Get-ManagedProcess 'ai-service'
    $workerProc = Get-ManagedProcess 'ai-worker'
    $healthOk = $false
    $modelReady = $false
    $modelVersion = $null
    $checksumsVerified = $false
    $modelDetail = $null
    $geminiAvailable = $false
    $geminiModel = $null
    $duplicateGeminiEnabled = $false
    $externalProcessingMode = if ($Config -and $Config['AI_EXTERNAL_PROCESSING_MODE']) { ([string]$Config['AI_EXTERNAL_PROCESSING_MODE']).Trim().ToUpperInvariant() } else { 'MANUAL_APPROVAL' }
    $workerQueue = if ($Config -and $Config['AI_WORKER_QUEUE']) { [string]$Config['AI_WORKER_QUEUE'] } else { 'civicsignal.ai-analysis.events' }

    $geminiEnabledConfig = if ($Config) { Test-Truthy $Config['GEMINI_ENABLED'] $false } else { $null }
    $geminiKeySetConfig = if ($Config) {
        $rawKey = [string]$Config['GEMINI_API_KEY']
        (-not [string]::IsNullOrWhiteSpace($rawKey)) -and ($rawKey -notlike 'replace-*')
    } else { $null }

    try {
        $h = Invoke-RestMethod -Uri "http://127.0.0.1:${port}/ai/health" -TimeoutSec 3 -NoProxy
        if ($h.status -eq 'ok') { $healthOk = $true }
    } catch { }

    if ($healthOk) {
        try {
            $r = Invoke-WebRequest -Uri "http://127.0.0.1:${port}/ai/ready" -TimeoutSec 3 -NoProxy -SkipHttpErrorCheck
            $rBody = if ($r.Content -is [byte[]]) { [Text.Encoding]::UTF8.GetString($r.Content) } else { [string]$r.Content }
            $rJson = $rBody | ConvertFrom-Json
            if ($r.StatusCode -eq 200) {
                $modelReady = $true
                $modelVersion = [string]$rJson.modelVersion
                $checksumsVerified = [bool]$rJson.checksumsVerified
                $geminiAvailable = [bool]$rJson.severityAvailable
            } else {
                $modelDetail = if ($rJson.detail) { [string]$rJson.detail } else { 'Model bundle not loaded.' }
            }
        } catch {
            $modelDetail = 'Unable to query /ai/ready.'
        }

        try {
            $m = Invoke-RestMethod -Uri "http://127.0.0.1:${port}/ai/models" -TimeoutSec 3 -NoProxy
            if (-not $modelVersion -and $m.classification -and $m.classification.modelVersion) {
                $modelVersion = [string]$m.classification.modelVersion
            }
            if ($m.severity) {
                $geminiAvailable = [bool]$m.severity.available
                $geminiModel = if ($m.severity.model) { [string]$m.severity.model } else { $null }
                if ($m.severity.externalProcessingMode) {
                    $externalProcessingMode = [string]$m.severity.externalProcessingMode
                }
            }
            if ($m.duplicateDetection) {
                $duplicateGeminiEnabled = [bool]$m.duplicateDetection.geminiComparisonEnabled
            }
        } catch { }
    }

    $queueInfo = Get-RabbitQueueInfo $Config $workerQueue
    $workerQueueDeclared = if ($queueInfo) { [bool]$queueInfo.exists } else { $null }
    $workerMessagesReady = if ($queueInfo) { $queueInfo.messagesReady } else { $null }
    $workerLogStarted = $false
    $workerLedgerPath = if ($Config -and $Config['AI_WORKER_STATE_DB']) { [string]$Config['AI_WORKER_STATE_DB'] } else { (Join-Path $State 'ai-worker.sqlite3') }
    $workerLedgerExists = Test-Path -LiteralPath $workerLedgerPath -PathType Leaf
    if ($workerProc) {
        $combined = ''
        foreach ($logFile in @((Join-Path $State 'ai-worker-error.log'), (Join-Path $State 'ai-worker.log'))) {
            if (Test-Path -LiteralPath $logFile) {
                $combined += (Get-Content -LiteralPath $logFile -Raw -ErrorAction SilentlyContinue)
            }
        }
        $workerLogStarted = ($combined -match 'Starting CivicSignal AI worker on queue')
    }
    $workerQueueOk = if ($null -ne $workerQueueDeclared) { $workerQueueDeclared } else { $true }
    $workerReady = [bool]$workerProc -and $workerQueueOk -and ($workerLogStarted -or $workerLedgerExists)

    $warnings = [Collections.Generic.List[string]]::new()
    if (-not $modelReady) {
        $warnings.Add("EfficientNet ONNX model is not ready ($($modelDetail ?? 'configure AI_MODEL_DIR and verify checksums')).")
    }
    if ($geminiEnabledConfig -eq $true -and $geminiKeySetConfig -eq $false) {
        $warnings.Add('GEMINI_ENABLED=true but GEMINI_API_KEY is missing or placeholder; local classification and manual severity fallback remain active.')
    }
    if ($workerProc -and -not $workerQueueOk) {
        $warnings.Add("ai-worker queue '$workerQueue' is not declared in RabbitMQ. Run Setup.ps1 to declare isolated lanes.")
    } elseif ($workerProc -and -not $workerReady) {
        $warnings.Add("ai-worker process is running (pid=$($workerProc.Id)) but has not confirmed startup initialization.")
    }

    [pscustomobject]@{
        serviceManaged = [bool]$serviceProc
        servicePid = if ($serviceProc) { $serviceProc.Id } else { $null }
        serviceHealthy = $healthOk
        modelReady = $modelReady
        modelVersion = $modelVersion
        checksumsVerified = $checksumsVerified
        modelDetail = $modelDetail
        geminiEnabledInEnv = $geminiEnabledConfig
        geminiKeyConfigured = $geminiKeySetConfig
        geminiAvailable = $geminiAvailable
        geminiModel = $geminiModel
        duplicateGeminiEnabled = $duplicateGeminiEnabled
        externalProcessingMode = $externalProcessingMode
        workerManaged = [bool]$workerProc
        workerPid = if ($workerProc) { $workerProc.Id } else { $null }
        workerQueue = $workerQueue
        workerQueueDeclared = $workerQueueDeclared
        workerMessagesReady = $workerMessagesReady
        workerLedgerReady = $workerLedgerExists
        workerReady = $workerReady
        pipelineReady = ($healthOk -and $modelReady -and $workerReady)
        warnings = $warnings.ToArray()
    }
}

function Wait-AppReady([string]$Name, $Config = $null) {
    if ($Name -eq 'ai-worker') {
        $logPath = Join-Path $State 'ai-worker-error.log'
        $outLog = Join-Path $State 'ai-worker.log'
        $timer = [Diagnostics.Stopwatch]::StartNew()
        while ($timer.Elapsed.TotalSeconds -lt 45) {
            if (-not (Get-ManagedProcess 'ai-worker')) {
                throw "ai-worker exited during startup. Check $logPath and $outLog."
            }
            $combined = ''
            if (Test-Path -LiteralPath $logPath) { $combined += (Get-Content -LiteralPath $logPath -Raw -ErrorAction SilentlyContinue) }
            if (Test-Path -LiteralPath $outLog) { $combined += (Get-Content -LiteralPath $outLog -Raw -ErrorAction SilentlyContinue) }
            if ($combined -match 'Starting CivicSignal AI worker on queue') {
                Write-Host 'ai-worker ready (background RabbitMQ consumer + Workflow reassessment poller).'
                return
            }
            Start-Sleep -Seconds 1
        }
        if (Get-ManagedProcess 'ai-worker') {
            Write-Host 'ai-worker process running (verify startup details in .local-dev/ai-worker-error.log).'
            return
        }
        throw "ai-worker was not ready after 45 seconds. Check $logPath."
    }

    $port = [int]$Apps[$Name]
    if ($Name -eq 'ai-service') {
        $failFast = $Config -and (Test-Truthy $Config['AI_FAIL_FAST_ON_MISSING_MODEL'] $false)
        $timer = [Diagnostics.Stopwatch]::StartNew()
        while ($timer.Elapsed.TotalSeconds -lt 90) {
            if (-not (Get-ManagedProcess 'ai-service')) {
                throw "ai-service exited during startup. Check $State/ai-service-error.log and $State/ai-service.log. Ensure AI_MODEL_DIR points to the verified EfficientNet ONNX bundle if AI_FAIL_FAST_ON_MISSING_MODEL=true."
            }
            $snap = Get-AiStatusSnapshot
            if ($snap.serviceHealthy) {
                if ($snap.modelReady) {
                    Write-Host "ai-service ready on port $port (model=$($snap.modelVersion), geminiAvailable=$($snap.geminiAvailable))."
                    return
                }
                if (-not $failFast) {
                    Write-Warning "ai-service is up on port $port, but EfficientNet model is not ready ($($snap.modelDetail)). Configure AI_MODEL_DIR in .env to enable local classification."
                    return
                }
            }
            Start-Sleep -Seconds 1
        }
        throw "ai-service was not ready on port $port after 90 seconds. Check $State/ai-service-error.log."
    }

    $angular = $Name -in @('portal', 'dashboard')
    $endpoint = if ($angular) { '/' } else { '/actuator/health' }
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ($timer.Elapsed.TotalSeconds -lt 180) {
        if (-not (Get-ManagedProcess $Name)) { throw "$Name exited during startup. Check $State/$Name-error.log and $State/$Name.log." }
        try {
            $response = Invoke-WebRequest -Uri "http://127.0.0.1:${port}$endpoint" -TimeoutSec 3 -NoProxy
            $content = $response.Content
            if ($content -is [byte[]]) { $content = [Text.Encoding]::UTF8.GetString($content) }
            if ($angular -or ($content | ConvertFrom-Json).status -eq 'UP') {
                Write-Host "$Name ready on port $port."
                return
            }
        } catch { }
        Start-Sleep -Seconds 2
    }
    throw "$Name was not ready after three minutes. Check $State/$Name.log."
}

function Wait-Discovery {
    $clients = @($Apps.Keys | Where-Object { $_ -notin @('eureka-server', 'ai-service', 'ai-worker', 'portal', 'dashboard') })
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ($timer.Elapsed.TotalSeconds -lt 90) {
        try {
            $registry = Invoke-RestMethod 'http://127.0.0.1:8761/eureka/apps' -Headers @{ Accept = 'application/json' } -TimeoutSec 3 -NoProxy
            $registered = @($registry.applications.application | Where-Object {
                @($_.instance | Where-Object status -eq 'UP').Count -gt 0
            } | Select-Object -ExpandProperty name)
            $missing = @($clients | Where-Object { $_ -notin $registered })
            if (-not $missing.Count) { Write-Host 'All five Eureka clients are registered UP.'; return }
        } catch { }
        Start-Sleep -Seconds 2
    }
    throw "Eureka did not register all five clients. Check the Eureka and service logs in $State."
}
