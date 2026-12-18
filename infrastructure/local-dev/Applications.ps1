function Get-ManagedProcess([string]$Name) {
    $recordPath = Join-Path $State "$Name.pid.json"
    if (-not (Test-Path -LiteralPath $recordPath)) { return }
    $record = Get-Content -LiteralPath $recordPath -Raw | ConvertFrom-Json
    $process = Get-Process -Id $record.id -ErrorAction SilentlyContinue
    if ($process -and $process.StartTime.ToUniversalTime().Ticks.ToString() -eq $record.started -and
        $process.ProcessName -eq $record.executable) { return $process }
    Remove-Item -LiteralPath $recordPath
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
        Remove-Item -LiteralPath (Join-Path $State "$Name.pid.json")
        Write-Host "Stopped $Name."
    }
}

function Assert-AppPorts {
    foreach ($name in $Apps.Keys) {
        if (Get-ManagedProcess $name) { continue }
        $port = $Apps[$name]
        if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
            throw "Port $port for $name is already in use by an unmanaged process. Stop that process from its original terminal, then retry."
        }
    }
}

function Get-AppEnvironment([string]$Name, $Config) {
    $values = @{
        SERVER_ADDRESS = '127.0.0.1'; SERVER_PORT = "$($Apps[$Name])"
        SERVICE_HOSTNAME = '127.0.0.1'; EUREKA_URL = 'http://127.0.0.1:8761/eureka/'
        AUTH_ELIGIBILITY_PRIVATE_JWK_FILE = $null
        AUTH_ELIGIBILITY_PUBLIC_JWK_FILE = $null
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
        'auth-service' {
            # Browser HTTP exception is confined to this loopback Auth child process.
            $values['AUTH_REFRESH_COOKIE_SECURE'] = 'false'
            $values['WORKFLOW_DIRECTORY_ENABLED'] = 'true'
            $values['CIVICSIGNAL_NOTIFICATION_DIRECTORY_ENABLED'] = 'true'
            $values['AUTH_WORKFLOW_URL'] = 'http://127.0.0.1:8083'
            $names += 'AUTH_JWT_PRIVATE_KEY_LOCATION', 'AUTH_JWT_RETIRED_PUBLIC_KEYS',
                'WORKFLOW_DIRECTORY_PUBLIC_JWK_FILE', 'NOTIFICATION_DIRECTORY_PUBLIC_JWK_FILE',
                'AUTH_ELIGIBILITY_PRIVATE_JWK_FILE'
        }
        'report-service' {
            $values['REPORT_PHOTO_ENABLED'] = 'true'
            $values['REPORT_PROJECTION_ENABLED'] = 'false'
            $values['CIVICSIGNAL_NOTIFICATION_DIRECTORY_ENABLED'] = 'true'
            $values['REPORT_AUTH_URL'] = 'http://127.0.0.1:8081'
            $values['REPORT_WORKFLOW_URL'] = 'http://127.0.0.1:8083'
            $names += 'REPORT_PHOTO_ENDPOINT', 'REPORT_PHOTO_BUCKET', 'REPORT_PHOTO_ACCESS_KEY',
                'REPORT_PHOTO_SECRET_KEY', 'REPORT_PHOTO_REGION', 'NOTIFICATION_DIRECTORY_PUBLIC_JWK_FILE'
        }
        'workflow-service' {
            $values['WORKFLOW_AUTH_URL'] = 'http://127.0.0.1:8081'
            $values['WORKFLOW_REPORT_URL'] = 'http://127.0.0.1:8082'
            $values['WORKFLOW_ELIGIBILITY_ENABLED'] = 'true'
            $names += 'WORKFLOW_DIRECTORY_PRIVATE_JWK_FILE', 'AUTH_ELIGIBILITY_PUBLIC_JWK_FILE'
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

function Build-BackendApp([string]$Name, [string]$Directory, [switch]$Offline) {
    $log = Join-Path $State "$Name-build.log"
    $mavenArgs = @('-B', '-ntp', '-DskipTests', 'package')
    if ($Offline) { $mavenArgs = @('-o') + $mavenArgs }
    Push-Location $Directory
    try {
        & .\mvnw.cmd @mavenArgs *> $log
        if ($LASTEXITCODE) {
            if ($Offline) { throw "$Name packaging failed offline. Retry without -OfflineMaven and check $log." }
            throw "$Name packaging failed. Check $log."
        }
    } finally {
        Pop-Location
    }
    $jars = @(Get-ChildItem -Path (Join-Path $Directory 'target') -Filter "$Name-*.jar" -File)
    if ($jars.Count -ne 1) { throw "Expected one runnable jar for $Name. Check the module's target directory." }
    $jars[0].FullName
}

function Build-SharedAngular {
    $frontend = Join-Path $Root 'frontend'
    $cli = Join-Path $frontend 'node_modules/@angular/cli/bin/ng.js'
    $log = Join-Path $State 'angular-shared-build.log'
    Push-Location $frontend
    try {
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

function Wait-AppReady([string]$Name) {
    $port = $Apps[$Name]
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
    $clients = @($Apps.Keys | Where-Object { $_ -notin @('eureka-server', 'portal', 'dashboard') })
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
