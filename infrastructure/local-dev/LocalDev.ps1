# Shared implementation for the Windows local development entry points.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (-not $IsWindows) { throw 'These local development scripts require Windows and PowerShell 7.4 or newer.' }
$Root = (Resolve-Path "$PSScriptRoot/../..").Path
$State = Join-Path $Root '.local-dev'
$DotEnv = Join-Path $Root '.env'
$ComposeArgs = @('compose', '--project-name', 'civicsignal', '--project-directory', $Root,
    '--env-file', $DotEnv, '-f', (Join-Path $Root 'docker-compose.yml'))
$Apps = [ordered]@{
    'eureka-server' = 8761
    # Start the Workflow verifier before Auth's eligibility sender and recovery scheduler.
    'workflow-service' = 8083
    'auth-service' = 8081
    'report-service' = 8082
    'notification-service' = 8084
    'api-gateway' = 8080
    'ai-service' = 8002
    # Background asynchronous consumer; does not bind a TCP port.
    'ai-worker' = 0
    'portal' = 4200
    'dashboard' = 4201
}
$InfraRequired = @('POSTGRES_USER', 'POSTGRES_PASSWORD', 'AUTH_DB_USER', 'AUTH_DB_PASSWORD',
    'REPORT_DB_USER', 'REPORT_DB_PASSWORD', 'WORKFLOW_DB_USER', 'WORKFLOW_DB_PASSWORD',
    'NOTIFICATION_DB_USER', 'NOTIFICATION_DB_PASSWORD', 'RABBITMQ_USER', 'RABBITMQ_PASSWORD',
    'MINIO_ROOT_USER', 'MINIO_ROOT_PASSWORD', 'REPORT_PHOTO_ACCESS_KEY', 'REPORT_PHOTO_SECRET_KEY')
$ConfigNames = $InfraRequired + @('DB_HOST', 'DB_PORT', 'RABBITMQ_HOST', 'RABBITMQ_PORT', 'RABBITMQ_VHOST',
    'REPORT_PHOTO_ENDPOINT', 'REPORT_PHOTO_BUCKET', 'REPORT_PHOTO_REGION', 'REPORT_PROJECTION_ENABLED',
    'AUTH_JWT_PRIVATE_KEY_LOCATION', 'AUTH_JWT_RETIRED_PUBLIC_KEYS', 'AUTH_JWT_ISSUER', 'AUTH_JWT_AUDIENCE',
    'AUTH_ELIGIBILITY_PRIVATE_JWK_FILE', 'AUTH_ELIGIBILITY_PUBLIC_JWK_FILE',
    'WORKFLOW_DIRECTORY_PRIVATE_JWK_FILE', 'WORKFLOW_DIRECTORY_PUBLIC_JWK_FILE',
    'NOTIFICATION_DIRECTORY_PRIVATE_JWK_FILE', 'NOTIFICATION_DIRECTORY_PUBLIC_JWK_FILE',
    'AI_WORKLOAD_PRIVATE_JWK_FILE', 'AI_WORKLOAD_PUBLIC_JWK_FILE',
    'CIVICSIGNAL_AI_NEARBY_ENABLED', 'CIVICSIGNAL_AI_REASSESSMENT_ENABLED',
    'AI_MODEL_DIR', 'AI_VERIFY_CHECKSUMS', 'AI_FAIL_FAST_ON_MISSING_MODEL',
    'AI_ORT_INTRA_OP_THREADS', 'AI_ORT_INTER_OP_THREADS',
    'AI_MINIO_ENABLED', 'AI_MINIO_ENDPOINT', 'AI_MINIO_BUCKET', 'AI_MINIO_ACCESS_KEY', 'AI_MINIO_SECRET_KEY', 'AI_MINIO_REGION',
    'GEMINI_ENABLED', 'GEMINI_API_KEY', 'GEMINI_MODEL', 'GEMINI_TIMEOUT_SECONDS', 'GEMINI_MAX_RETRIES',
    'AI_COST_CATALOG_PATH', 'AI_COST_ALLOW_DEMO_FALLBACK',
    'AI_RABBITMQ_HOST', 'AI_RABBITMQ_PORT', 'AI_RABBITMQ_VHOST', 'AI_RABBITMQ_USER', 'AI_RABBITMQ_PASSWORD',
    'AI_WORKER_QUEUE', 'AI_WORKER_RETRY_PREFIX', 'AI_WORKER_STATE_DB',
    'AI_WORKER_ALLOW_EXTERNAL_GEMINI', 'AI_EXTERNAL_PROCESSING_MODE', 'AI_APPROVED_SYNTHETIC_MANIFEST_FILE',
    'DUPLICATE_DETECTION_ENABLED', 'DUPLICATE_GEMINI_ENABLED', 'DUPLICATE_RADIUS_METERS',
    'DUPLICATE_TIME_WINDOW_DAYS', 'DUPLICATE_MAX_CANDIDATES',
    'AI_REPORT_URL', 'AI_WORKFLOW_URL',
    'NOTIFICATION_EMAIL_ENABLED', 'AUTH_EMAIL_ENABLED', 'AUTH_PORTAL_BASE_URL', 'AUTH_DASHBOARD_BASE_URL',
    'AUTH_PASSWORD_RESET_EXPIRY_MINUTES', 'SMTP_HOST', 'SMTP_PORT', 'SMTP_FROM', 'SMTP_USERNAME', 'SMTP_PASSWORD',
    'SMTP_STARTTLS_REQUIRED')

function Test-Truthy($Value, [bool]$Default = $false) {
    if ($null -eq $Value) { return $Default }
    $text = ([string]$Value).Trim().ToLowerInvariant()
    if (-not $text) { return $Default }
    $text -in @('1', 'true', 'yes', 'on')
}

function Get-Tool([string]$Name, [string]$Install) {
    $command = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $command) { throw "Missing $Name. $Install" }
    $command.Source
}

function Assert-LocalDocker {
    $script:Docker = Get-Tool docker.exe 'Install Docker Desktop and start its Linux engine.'
    $endpoint = $env:DOCKER_HOST
    if ($env:DOCKER_CONTEXT -or -not $endpoint) {
        $endpoint = & $Docker context inspect --format '{{.Endpoints.docker.Host}}' 2>$null
        if ($LASTEXITCODE) { throw 'Select the local Docker Desktop context and retry.' }
    }
    if ($endpoint -notmatch '^npipe:/{2,4}\./pipe/') {
        throw 'Select the local Windows Docker Desktop named-pipe context. Remote Docker engines are unsupported.'
    }
    $os = & $Docker info --format '{{.OSType}}' 2>$null
    if ($LASTEXITCODE -or $os -ne 'linux') { throw 'Start Docker Desktop with Linux containers and retry.' }
    $compose = & $Docker compose version --short 2>$null
    if ($LASTEXITCODE -or $compose -notmatch '^v?(\d+\.\d+\.\d+)' -or [version]$Matches[1] -lt '2.24.0') {
        throw 'Docker Compose 2.24 or newer is required. Update Docker Desktop.'
    }
}

function Assert-AppTools {
    $script:Java = Get-Tool java.exe 'Install the Java 21 JDK and add it to PATH.'
    $javac = Get-Tool javac.exe 'Install the Java 21 JDK, including javac.'
    $jdk = & $javac -version 2>&1 | Out-String
    $version = & $Java -version 2>&1 | Out-String
    if ($jdk -notmatch 'javac 21\b' -or $version -notmatch 'version "21\b') {
        throw 'Use Java 21 for both java and javac. Ensure JAVA_HOME, when set, points to the same JDK.'
    }
    if ($env:JAVA_HOME) {
        $wrapperJava = Join-Path $env:JAVA_HOME 'bin/javac.exe'
        if (-not (Test-Path -LiteralPath $wrapperJava) -or ((& $wrapperJava -version 2>&1 | Out-String) -notmatch 'javac 21\b')) {
            throw 'JAVA_HOME must point to the Java 21 JDK used by the Maven wrappers.'
        }
    }
    $script:Node = Get-Tool node.exe 'Install Node.js 26.13.1 (the CI version).'
    $script:Npm = Get-Tool npm.cmd 'Install npm with Node.js.'
    if ((& $Node --version) -notmatch '^v26\.\d+\.\d+$') { throw 'Use Node.js 26.x, matching the Angular CI major version.' }
    if ((& $Npm --version) -notmatch '^11\.\d+\.\d+$') { throw 'Use npm 11.x, matching the frontend package manager.' }
}

function Assert-PlainPath([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Local state and key paths must not be links.' }
}

function Protect-LocalPath([string]$Path, [switch]$Directory) {
    Assert-PlainPath $Path
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User
    $acl = if ($Directory) { [Security.AccessControl.DirectorySecurity]::new() }
        else { [Security.AccessControl.FileSecurity]::new() }
    $acl.SetAccessRuleProtection($true, $false)
    $inheritance = if ($Directory) { 'ContainerInherit, ObjectInherit' } else { 'None' }
    $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new(
        $sid, 'FullControl', $inheritance, 'None', 'Allow'))
    try {
        if ($Directory) { [IO.FileSystemAclExtensions]::SetAccessControl([IO.DirectoryInfo]::new($Path), $acl) }
        else { [IO.FileSystemAclExtensions]::SetAccessControl([IO.FileInfo]::new($Path), $acl) }
    } catch { throw 'Could not restrict a local file or directory to the current Windows user. Check file ownership and use an NTFS volume.' }
}

function Enter-LocalRun {
    if (-not (Test-Path -LiteralPath $State)) {
        [void][IO.Directory]::CreateDirectory($State)
    }
    Protect-LocalPath $State -Directory
    $lockPath = Join-Path $State 'operation.lock'
    if (Test-Path -LiteralPath $lockPath) { Assert-PlainPath $lockPath }
    try {
        [IO.File]::Open($lockPath, 'OpenOrCreate', 'ReadWrite', 'None')
    } catch {
        throw 'Another CivicSignal setup/start/stop is running, or the local state folder is not writable.'
    }
}

function Get-LocalConfiguration {
    if (Test-Path -LiteralPath $DotEnv -PathType Leaf) { Protect-LocalPath $DotEnv }
    # Parse exactly the supported variables with Compose's own dotenv syntax and precedence.
    # Render a synthetic service without creating containers or printing its environment.
    $request = @{ services = @{ config = @{ image = 'scratch'; environment = $ConfigNames } } } |
        ConvertTo-Json -Depth 5 -Compress
    $lines = $request | & $Docker compose --project-directory $Root --env-file $DotEnv -f - config --format json 2>$null
    if ($LASTEXITCODE) { throw 'Compose could not load .env. Check its dotenv syntax and required settings.' }
    try { $config = ($lines | Out-String | ConvertFrom-Json -AsHashtable).services.config.environment }
    catch { throw 'Unable to read resolved local settings from Docker Compose.' }
    foreach ($name in $InfraRequired) {
        if ([string]::IsNullOrWhiteSpace($config[$name])) {
            throw "Set $name in the ignored root .env. Use the existing value if the service is already provisioned."
        }
    }
    if ($InfraRequired | Where-Object { $config[$_] -like 'replace-local-*' }) {
        Write-Warning 'Existing sample passwords were retained for loopback development. Coordinate any rotation with the stored service credentials.'
    }
    $config
}

function Assert-LocalEndpoint($Config, [string]$Name, [string[]]$Allowed) {
    if ($Config[$Name] -and $Config[$Name] -cnotin $Allowed) {
        throw "Set $Name to a supported loopback value for these local scripts. See docs/LOCAL-DEVELOPMENT.md."
    }
}

function Invoke-LocalCompose([string]$Hint, [string[]]$Command) {
    # Compose errors may contain rendered values. Keep them out of shared terminals and logs.
    & $Docker @ComposeArgs @Command *> $null
    if ($LASTEXITCODE) { throw $Hint }
}

function Invoke-WithEnvironment([hashtable]$Values, [scriptblock]$Action) {
    $previous = @{}
    try {
        foreach ($name in $Values.Keys) {
            $previous[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
            if ($null -eq $Values[$name]) {
                Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue
            } else {
                [Environment]::SetEnvironmentVariable($name, $Values[$name], 'Process')
            }
        }
        & $Action
    } finally {
        foreach ($name in $previous.Keys) {
            if ($null -eq $previous[$name]) {
                Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue
            } else {
                [Environment]::SetEnvironmentVariable($name, $previous[$name], 'Process')
            }
        }
    }
}
