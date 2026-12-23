# Shared implementation for the Windows local development entry points.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (-not $IsWindows) { throw 'These local development scripts require Windows and PowerShell 7.4 or newer.' }
$Root = (Resolve-Path "$PSScriptRoot/../..").Path
$State = Join-Path $Root '.local-dev'
$DotEnv = Join-Path $Root '.env'
$DefaultModelDir = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'CivicSignal\models\classification\v1'
$ExpectedModelVersion = 'efficientnet_b0_cls_v1'
$ExpectedModelOnnxSha256 = '400800ad4c842a0efc8cf1bca634895873b9853c6ff677a933a3cd78500ab739'
$RequiredModelArtifacts = @('model.onnx', 'class_mapping.json', 'preprocessing.json', 'model_metadata.json')
$RequiredModelManifest = 'artifact_checksums.sha256'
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
$BackendServices = @('eureka-server', 'workflow-service', 'auth-service', 'report-service', 'notification-service', 'api-gateway')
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

function Test-AllPrerequisites {
    $checks = [Collections.Generic.List[object]]::new()
    $addCheck = {
        param([string]$Name, [bool]$Ok, [string]$Version, [string]$Install)
        $checks.Add([pscustomobject]@{
            name = $Name
            ok = $Ok
            version = $Version
            install = $Install
        })
    }

    # PowerShell 7.4+
    $psVer = $PSVersionTable.PSVersion
    & $addCheck 'PowerShell 7.4+' ($psVer -ge [version]'7.4.0') $psVer.ToString() 'Install PowerShell 7.4+ (winget install Microsoft.PowerShell) and run via pwsh.'

    # Git
    $gitCmd = Get-Command git.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($gitCmd) {
        $gitVer = (& $gitCmd.Source --version 2>$null | Out-String).Trim()
        & $addCheck 'Git' ($LASTEXITCODE -eq 0 -and -not [string]::IsNullOrWhiteSpace($gitVer)) $gitVer 'Install Git for Windows (winget install Git.Git).'
    } else {
        & $addCheck 'Git' $false 'missing' 'Install Git for Windows (winget install Git.Git) and add it to PATH.'
    }

    # Java 21 JDK + JAVA_HOME
    $javaCmd = Get-Command java.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    $javacCmd = Get-Command javac.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($javaCmd -and $javacCmd) {
        $javaOut = (& $javaCmd.Source -version 2>&1 | Out-String).Trim()
        $javacOut = (& $javacCmd.Source -version 2>&1 | Out-String).Trim()
        $javaHomeOk = $true
        $javaHomeNote = ''
        if ($env:JAVA_HOME) {
            $homeJavac = Join-Path $env:JAVA_HOME 'bin/javac.exe'
            if (-not (Test-Path -LiteralPath $homeJavac) -or ((& $homeJavac -version 2>&1 | Out-String) -notmatch 'javac 21\b')) {
                $javaHomeOk = $false
                $javaHomeNote = ' (JAVA_HOME mismatch)'
            }
        }
        $javaOk = ($javacOut -match 'javac 21\b') -and ($javaOut -match 'version "21\b') -and $javaHomeOk
        & $addCheck 'Java 21 JDK' $javaOk "$javacOut$javaHomeNote" 'Install Eclipse Temurin / OpenJDK 21 (winget install EclipseAdoptium.Temurin.21.JDK) and align JAVA_HOME.'
    } else {
        & $addCheck 'Java 21 JDK' $false 'missing' 'Install Java 21 JDK (winget install EclipseAdoptium.Temurin.21.JDK) with java and javac on PATH.'
    }

    # Maven wrappers
    $missingWrappers = @($BackendServices | Where-Object { -not (Test-Path -LiteralPath (Join-Path $Root "backend/$_/mvnw.cmd") -PathType Leaf) })
    $mvnCmd = Get-Command mvn.cmd -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    $mvnNote = if ($missingWrappers.Count -eq 0) {
        if ($mvnCmd) { 'mvnw.cmd wrappers present (+ global mvn)' } else { 'mvnw.cmd wrappers present (6/6 services)' }
    } else {
        "missing wrapper(s): $($missingWrappers -join ', ')"
    }
    & $addCheck 'Maven wrappers' ($missingWrappers.Count -eq 0) $mvnNote 'Restore repository Maven wrappers under backend/*/mvnw.cmd (git checkout -- backend).'

    # Python 3.12
    $pyCmd = Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($pyCmd) {
        $pyVer = (& $pyCmd.Source --version 2>&1 | Out-String).Trim()
        & $addCheck 'Python 3.12' ($pyVer -match '^Python 3\.12\.') $pyVer 'Install Python 3.12 (winget install Python.Python.3.12) and ensure python.exe is on PATH.'
    } else {
        & $addCheck 'Python 3.12' $false 'missing' 'Install Python 3.12 (winget install Python.Python.3.12) and add it to PATH.'
    }

    # Node.js 26 + npm 11
    $nodeCmd = Get-Command node.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    $npmCmd = Get-Command npm.cmd -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($nodeCmd -and $npmCmd) {
        $nodeVer = (& $nodeCmd.Source --version 2>$null | Out-String).Trim()
        $npmVer = (& $npmCmd.Source --version 2>$null | Out-String).Trim()
        $nodeOk = ($nodeVer -match '^v26\.\d+\.\d+$') -and ($npmVer -match '^11\.\d+\.\d+$')
        & $addCheck 'Node.js 26 & npm 11' $nodeOk "node $nodeVer / npm $npmVer" 'Install Node.js 26.x (CI uses 26.13.1 with npm 11.x).'
    } else {
        & $addCheck 'Node.js 26 & npm 11' $false 'missing' 'Install Node.js 26.x (includes npm 11.x) and add it to PATH.'
    }

    # Docker Desktop + Compose 2.24+
    $dockerCmd = Get-Command docker.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($dockerCmd) {
        $dockerOk = $false
        $dockerVer = 'unavailable'
        try {
            Assert-LocalDocker
            $composeVer = (& $dockerCmd.Source compose version --short 2>$null | Out-String).Trim()
            $dockerVer = "Linux engine / Compose $composeVer"
            $dockerOk = $true
        } catch {
            $dockerVer = $_.Exception.Message
        }
        & $addCheck 'Docker Desktop & Compose' $dockerOk $dockerVer 'Start Docker Desktop with Linux containers (WSL2) and Compose 2.24+.'
    } else {
        & $addCheck 'Docker Desktop & Compose' $false 'missing' 'Install Docker Desktop for Windows (Linux containers / WSL2) and start it.'
    }

    $checks.ToArray()
}

function Assert-AllPrerequisites {
    $results = @(Test-AllPrerequisites)
    Write-Host 'Prerequisite check:'
    foreach ($item in $results) {
        $mark = if ($item.ok) { '[OK]  ' } else { '[FAIL]' }
        Write-Host ("  {0} {1,-26} {2}" -f $mark, $item.name, $item.version)
    }
    $failed = @($results | Where-Object { -not $_.ok })
    if ($failed.Count -gt 0) {
        $guidance = ($failed | ForEach-Object { "  - $($_.name): $($_.install)" }) -join "`n"
        throw "Missing or incompatible prerequisites. Install or configure the following without modifying system policies automatically:`n$guidance"
    }
    Assert-LocalDocker
    Assert-AppTools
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

function Format-DotEnvValue([string]$Value, [switch]$Path) {
    if ($null -eq $Value) { return '' }
    $normalized = $Value
    if ($Path) {
        # Forward slashes work in PowerShell, Python Path(), Docker Compose, and Java .properties import without backslash escaping pitfalls.
        $normalized = $normalized.Replace('\', '/')
    }
    if ($normalized -match '[\r\n]') {
        throw 'Environment values in .env cannot contain line breaks.'
    }
    if ($normalized -eq '') { return '' }
    # Quote values with spaces, hash, quotes, leading/trailing whitespace, or dollar signs (single quotes disable Compose interpolation).
    if ($normalized -match '[\s#$"''`]' -or $normalized -ne $normalized.Trim()) {
        if ($normalized.Contains("'")) {
            $escaped = $normalized.Replace('\', '\\').Replace('"', '\"').Replace('$', '$$')
            return "`"$escaped`""
        }
        return "'$normalized'"
    }
    $normalized
}

function Get-DotEnvKeyNames([string]$Path) {
    $keys = [Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $keys }
    foreach ($line in [IO.File]::ReadAllLines($Path)) {
        if ($line -match '^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=') {
            [void]$keys.Add($Matches[1])
        }
    }
    $keys
}

function Set-DotEnvEntries([string]$Path, [System.Collections.IDictionary]$Updates, [string[]]$PathKeys = @('AI_MODEL_DIR', 'AI_COST_CATALOG_PATH', 'AI_WORKER_STATE_DB', 'AI_APPROVED_SYNTHETIC_MANIFEST_FILE')) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "Expected .env file at $Path."
    }
    Assert-PlainPath $Path
    $lines = [Collections.Generic.List[string]]::new([IO.File]::ReadAllLines($Path))
    $seen = [Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -match '^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=') {
            $key = $Matches[1]
            if ($Updates.Contains($key)) {
                $isPath = $key -in $PathKeys
                $formatted = Format-DotEnvValue ([string]$Updates[$key]) -Path:$isPath
                $lines[$i] = "$key=$formatted"
                [void]$seen.Add($key)
            }
        }
    }
    $appended = [Collections.Generic.List[string]]::new()
    foreach ($key in $Updates.Keys) {
        if (-not $seen.Contains([string]$key)) {
            $isPath = ([string]$key) -in $PathKeys
            $formatted = Format-DotEnvValue ([string]$Updates[$key]) -Path:$isPath
            $appended.Add("$key=$formatted")
        }
    }
    if ($appended.Count -gt 0) {
        if ($lines.Count -gt 0 -and -not [string]::IsNullOrWhiteSpace($lines[$lines.Count - 1])) {
            $lines.Add('')
        }
        foreach ($entry in $appended) { $lines.Add($entry) }
    }
    $temp = Join-Path $State ([guid]::NewGuid().ToString('N'))
    try {
        [IO.File]::WriteAllText($temp, ($lines -join "`r`n") + "`r`n", [Text.UTF8Encoding]::new($false))
        [IO.File]::Move($temp, $Path, $true)
    } finally {
        if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -ErrorAction SilentlyContinue }
    }
    Protect-LocalPath $Path
}

function Test-ModelBundle([string]$ModelDir, [switch]$AllowUnpinnedOnnxHash) {
    $errors = [Collections.Generic.List[string]]::new()
    $warnings = [Collections.Generic.List[string]]::new()
    $verifiedFiles = [ordered]@{}
    $resolvedDir = $null
    $modelVersion = $null
    $onnxHash = $null

    if ([string]::IsNullOrWhiteSpace($ModelDir)) {
        $errors.Add('AI_MODEL_DIR is not configured.')
    } elseif (-not (Test-Path -LiteralPath $ModelDir -PathType Container)) {
        $errors.Add("Model directory does not exist: $ModelDir")
    } else {
        $resolvedDir = (Resolve-Path -LiteralPath $ModelDir).Path
        $manifestPath = Join-Path $resolvedDir $RequiredModelManifest
        foreach ($req in ($RequiredModelArtifacts + @($RequiredModelManifest))) {
            $p = Join-Path $resolvedDir $req
            if (-not (Test-Path -LiteralPath $p -PathType Leaf)) {
                $errors.Add("Missing required model artifact: $req")
            }
        }
        if (-not (Test-Path -LiteralPath (Join-Path $resolvedDir 'MODEL_CARD.md') -PathType Leaf)) {
            $warnings.Add('MODEL_CARD.md is absent from the model directory (recommended for provenance documentation).')
        }

        if (Test-Path -LiteralPath $manifestPath -PathType Leaf) {
            $lineNo = 0
            foreach ($rawLine in [IO.File]::ReadAllLines($manifestPath)) {
                $lineNo++
                $line = $rawLine.Trim()
                if (-not $line) { continue }
                if ($line -notmatch '^([0-9a-fA-F]{64})\s+(.+)$') {
                    $errors.Add("Malformed checksum entry in $RequiredModelManifest at line $lineNo.")
                    continue
                }
                $expectedHash = $Matches[1].ToLowerInvariant()
                $relFile = $Matches[2].Trim()
                if ([IO.Path]::IsPathRooted($relFile) -or $relFile.Contains('..') -or $relFile.Contains('/') -or $relFile.Contains('\')) {
                    $errors.Add("Unsafe filename in ${RequiredModelManifest}: $relFile")
                    continue
                }
                $targetPath = Join-Path $resolvedDir $relFile
                if (-not (Test-Path -LiteralPath $targetPath -PathType Leaf)) {
                    $errors.Add("Checksum manifest references missing file: $relFile")
                    continue
                }
                $actualHash = (Get-FileHash -LiteralPath $targetPath -Algorithm SHA256).Hash.ToLowerInvariant()
                if ($actualHash -ne $expectedHash) {
                    $errors.Add("SHA-256 mismatch for $relFile (expected $expectedHash, got $actualHash).")
                    continue
                }
                $verifiedFiles[$relFile] = $actualHash
            }
            foreach ($req in $RequiredModelArtifacts) {
                if (-not $verifiedFiles.Contains($req)) {
                    $errors.Add("$RequiredModelManifest does not cover required artifact: $req")
                }
            }
            if ($verifiedFiles.Contains('model.onnx')) {
                $onnxHash = [string]$verifiedFiles['model.onnx']
                if (-not $AllowUnpinnedOnnxHash -and $onnxHash -cne $ExpectedModelOnnxSha256) {
                    $errors.Add("model.onnx SHA-256 ($onnxHash) does not match verified EfficientNet-B0 v1 digest ($ExpectedModelOnnxSha256).")
                }
            }
        }

        $metaPath = Join-Path $resolvedDir 'model_metadata.json'
        if (Test-Path -LiteralPath $metaPath -PathType Leaf) {
            try {
                $meta = Get-Content -LiteralPath $metaPath -Raw | ConvertFrom-Json -AsHashtable
                $modelVersion = if ($meta.ContainsKey('model_version')) { [string]$meta['model_version'] }
                    elseif ($meta.ContainsKey('modelVersion')) { [string]$meta['modelVersion'] } else { $null }
                if ([string]::IsNullOrWhiteSpace($modelVersion)) {
                    $errors.Add('model_metadata.json is missing model_version.')
                } elseif ($modelVersion -cne $ExpectedModelVersion) {
                    $warnings.Add("Model version is '$modelVersion' (expected '$ExpectedModelVersion').")
                }
                $tempVal = $null
                $thresholdVal = $null
                if ($meta.ContainsKey('inference_contract') -and $meta['inference_contract'] -is [hashtable]) {
                    $ic = $meta['inference_contract']
                    if ($ic.ContainsKey('temperature_scaling')) { $tempVal = [double]$ic['temperature_scaling'] }
                    if ($ic.ContainsKey('recommended_confidence_threshold')) { $thresholdVal = [double]$ic['recommended_confidence_threshold'] }
                } elseif ($meta.ContainsKey('calibration') -and $meta['calibration'] -is [hashtable] -and $meta['calibration'].ContainsKey('temperature')) {
                    $tempVal = [double]$meta['calibration']['temperature']
                } elseif ($meta.ContainsKey('temperature')) {
                    $tempVal = [double]$meta['temperature']
                }
                if ($null -eq $tempVal -or [double]::IsNaN($tempVal) -or $tempVal -le 0) {
                    $errors.Add('model_metadata.json is missing a valid positive calibration temperature.')
                }
                if ($null -ne $thresholdVal -and ([double]::IsNaN($thresholdVal) -or $thresholdVal -lt 0 -or $thresholdVal -gt 1)) {
                    $errors.Add('model_metadata.json has an invalid confidence threshold.')
                }
                if ($meta.ContainsKey('inference_runtime_contract') -and $meta['inference_runtime_contract'] -is [hashtable]) {
                    $rc = $meta['inference_runtime_contract']
                    if ($rc.ContainsKey('execution_provider') -and [string]$rc['execution_provider'] -cne 'CPUExecutionProvider') {
                        $errors.Add("model_metadata.json execution_provider must be CPUExecutionProvider (got $($rc['execution_provider'])).")
                    }
                    if ($rc.ContainsKey('graph_optimization_level') -and [string]$rc['graph_optimization_level'] -cne 'ORT_ENABLE_EXTENDED') {
                        $errors.Add("model_metadata.json graph_optimization_level must be ORT_ENABLE_EXTENDED (got $($rc['graph_optimization_level'])).")
                    }
                }
            } catch {
                $errors.Add('model_metadata.json could not be parsed as valid JSON.')
            }
        }

        $mappingPath = Join-Path $resolvedDir 'class_mapping.json'
        if (Test-Path -LiteralPath $mappingPath -PathType Leaf) {
            try {
                $mapping = Get-Content -LiteralPath $mappingPath -Raw | ConvertFrom-Json -AsHashtable
                $canonical = @('POTHOLE', 'WASTE', 'STREETLIGHT', 'OTHER')
                $classes = $null
                if ($mapping.ContainsKey('canonical_order')) { $classes = @($mapping['canonical_order']) }
                elseif ($mapping.ContainsKey('classes')) { $classes = @($mapping['classes']) }
                elseif ($mapping.ContainsKey('class_to_idx') -and $mapping['class_to_idx'] -is [hashtable]) {
                    $classes = @($mapping['class_to_idx'].GetEnumerator() | Sort-Object Value | ForEach-Object { $_.Key })
                }
                if ($null -eq $classes -or ($classes -join ',') -cne ($canonical -join ',')) {
                    $errors.Add('class_mapping.json does not match canonical class order POTHOLE,WASTE,STREETLIGHT,OTHER.')
                }
            } catch {
                $errors.Add('class_mapping.json could not be parsed as valid JSON.')
            }
        }

        $prepPath = Join-Path $resolvedDir 'preprocessing.json'
        if (Test-Path -LiteralPath $prepPath -PathType Leaf) {
            try {
                [void](Get-Content -LiteralPath $prepPath -Raw | ConvertFrom-Json -AsHashtable)
            } catch {
                $errors.Add('preprocessing.json could not be parsed as valid JSON.')
            }
        }
    }

    [pscustomobject]@{
        valid = ($errors.Count -eq 0)
        modelDir = $resolvedDir
        modelVersion = $modelVersion
        modelOnnxSha256 = $onnxHash
        verifiedCount = $verifiedFiles.Count
        verifiedFiles = $verifiedFiles
        errors = $errors.ToArray()
        warnings = $warnings.ToArray()
    }
}

function Import-ModelArchive([string]$ArchivePath, [string]$DestinationDir = $DefaultModelDir) {
    if (-not (Test-Path -LiteralPath $ArchivePath -PathType Leaf)) {
        throw "Model archive not found: $ArchivePath"
    }
    if ([IO.Path]::GetExtension($ArchivePath) -ine '.zip') {
        throw 'Only .zip model bundle archives are supported by -ModelArchive. Extract other archive formats manually and pass -ModelDir.'
    }
    $staging = Join-Path $State ('model-import-' + [guid]::NewGuid().ToString('N'))
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    try {
        [void][IO.Directory]::CreateDirectory($staging)
        $stagingFull = (Resolve-Path -LiteralPath $staging).Path
        $archive = [IO.Compression.ZipFile]::OpenRead((Resolve-Path -LiteralPath $ArchivePath).Path)
        try {
            foreach ($entry in $archive.Entries) {
                if ([string]::IsNullOrEmpty($entry.Name)) { continue }
                $dest = [IO.Path]::GetFullPath((Join-Path $stagingFull $entry.FullName))
                if (-not $dest.StartsWith($stagingFull + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
                    throw "Refusing unsafe archive entry path: $($entry.FullName)"
                }
                $parent = Split-Path -Path $dest -Parent
                if (-not (Test-Path -LiteralPath $parent)) { [void][IO.Directory]::CreateDirectory($parent) }
                [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $dest, $true)
            }
        } finally {
            $archive.Dispose()
        }

        # Locate the directory containing artifact_checksums.sha256 (either archive root or one nested folder such as v1/).
        $manifest = Get-ChildItem -LiteralPath $stagingFull -Filter $RequiredModelManifest -Recurse -File | Select-Object -First 1
        if (-not $manifest) {
            throw "Archive does not contain $RequiredModelManifest."
        }
        $sourceDir = $manifest.DirectoryName
        $check = Test-ModelBundle $sourceDir
        if (-not $check.valid) {
            throw ("Imported model archive failed integrity verification:`n  - " + ($check.errors -join "`n  - "))
        }

        if (-not (Test-Path -LiteralPath $DestinationDir)) {
            [void][IO.Directory]::CreateDirectory($DestinationDir)
        }
        $destFull = (Resolve-Path -LiteralPath $DestinationDir).Path
        Get-ChildItem -LiteralPath $sourceDir -Force | ForEach-Object {
            Copy-Item -LiteralPath $_.FullName -Destination $destFull -Recurse -Force
        }
        Test-ModelBundle $destFull
    } finally {
        if (Test-Path -LiteralPath $staging) {
            Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue
        }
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
