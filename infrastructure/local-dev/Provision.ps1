function Initialize-DotEnv {
    if (Test-Path -LiteralPath $DotEnv -PathType Leaf) { return }
    $existing = & $Docker volume ls --quiet --filter 'label=com.docker.compose.project=civicsignal' 2>$null
    if ($LASTEXITCODE -or $existing) {
        throw 'Restore the existing ignored root .env from your secure backup before using these volumes.'
    }
    $existing = & $Docker ps --all --quiet --filter 'label=com.docker.compose.project=civicsignal' 2>$null
    if ($LASTEXITCODE -or $existing) {
        throw 'Restore the existing ignored root .env from your secure backup before using these containers.'
    }
    $contents = [IO.File]::ReadAllText((Join-Path $Root '.env.example'))
    foreach ($name in ($InfraRequired + @('AI_MINIO_ACCESS_KEY', 'AI_MINIO_SECRET_KEY')) |
            Where-Object { $_ -like '*PASSWORD' -or $_ -like '*_KEY' }) {
        $value = if ($name -eq 'REPORT_PHOTO_ACCESS_KEY') {
            'report-' + [guid]::NewGuid().ToString('N')
        } elseif ($name -eq 'AI_MINIO_ACCESS_KEY') {
            'ai-reader-' + [guid]::NewGuid().ToString('N')
        } else {
            [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).ToLowerInvariant()
        }
        $contents = $contents -creplace "(?m)^$name=[^\r\n]*", "$name=$value"
    }
    Write-NewLocalFile $DotEnv $contents
    Protect-LocalPath $DotEnv
    Write-Host 'Created the ignored .env with new local credentials. Back it up securely.'
}

function Get-ProvisioningPython {
    $python = Get-Tool python.exe 'Install Python 3.12 and add it to PATH.'
    if ((& $python --version) -notmatch '^Python 3\.12\.') { throw 'Use Python 3.12 for local provisioning.' }
    $venvPath = Join-Path $State 'python'
    $venvPython = Join-Path $venvPath 'Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $venvPython)) {
        & $python -m venv $venvPath 2>&1 | Out-Null
        if ($LASTEXITCODE) { throw 'Unable to create the local Python virtual environment under .local-dev.' }
    }
    $requirements = Join-Path $PSScriptRoot 'requirements.txt'
    $rabbitRequirements = Join-Path $Root 'infrastructure/rabbitmq/requirements.txt'
    $hash = "$((Get-FileHash $requirements).Hash) $((Get-FileHash $rabbitRequirements).Hash)"
    $stamp = Join-Path $State 'python-requirements.sha256'
    if ((Test-Path -LiteralPath $stamp) -and [IO.File]::ReadAllText($stamp) -eq $hash) {
        & $venvPython -c 'import minio, pika' *> $null
        if (-not $LASTEXITCODE) { return $venvPython }
    }
    & $venvPython -m pip --disable-pip-version-check install -r $requirements *> $null
    if ($LASTEXITCODE) { throw 'Python dependency installation failed. Check package-index connectivity and retry setup.' }
    [IO.File]::WriteAllText($stamp, $hash)
    $venvPython
}

function Get-AiPython {
    $python = Get-Tool python.exe 'Install Python 3.12 and add it to PATH.'
    if ((& $python --version) -notmatch '^Python 3\.12\.') { throw 'Use Python 3.12 for the AI service virtual environment.' }
    $aiDir = Join-Path $Root 'ai-service'
    $venvPath = Join-Path $aiDir '.venv'
    $venvPython = Join-Path $venvPath 'Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $venvPython)) {
        Write-Host 'Creating ai-service Python 3.12 virtual environment...'
        & $python -m venv $venvPath 2>&1 | Out-Null
        if ($LASTEXITCODE) { throw 'Unable to create the ai-service Python virtual environment.' }
    }
    $requirements = Join-Path $aiDir 'requirements.txt'
    $hash = (Get-FileHash $requirements).Hash
    $stamp = Join-Path $State 'ai-requirements.sha256'
    if ((Test-Path -LiteralPath $stamp) -and [IO.File]::ReadAllText($stamp) -eq $hash) {
        & $venvPython -c 'import fastapi, uvicorn, onnxruntime, PIL, pika, httpx, google.genai, cryptography' *> $null
        if (-not $LASTEXITCODE) { return $venvPython }
    }
    # If an existing manually prepared ai-service/.venv already satisfies all required imports, stamp and reuse it.
    & $venvPython -c 'import fastapi, uvicorn, onnxruntime, PIL, pika, httpx, google.genai, cryptography' *> $null
    if (-not $LASTEXITCODE) {
        [IO.File]::WriteAllText($stamp, $hash)
        return $venvPython
    }
    Write-Host 'Installing ai-service Python dependencies from ai-service/requirements.txt...'
    $log = Join-Path $State 'ai-pip-install.log'
    & $venvPython -m pip --disable-pip-version-check install -r $requirements *> $log
    if ($LASTEXITCODE) { throw "AI Python dependency installation failed. Check $log and retry." }
    [IO.File]::WriteAllText($stamp, $hash)
    $venvPython
}

function Test-ServiceDatabases {
    foreach ($service in @('auth', 'report', 'workflow', 'notification')) {
        $prefix = $service.ToUpperInvariant()
        # Values are read inside the existing container, never printed or sent in command arguments.
        $sql = "SELECT current_user = pg_catalog.pg_get_userbyid(datdba) FROM pg_catalog.pg_database WHERE datname = current_database();"
        $check = 'PGPASSWORD="$(printenv "$1")" psql -h 127.0.0.1 -U "$(printenv "$2")" -d "$3" -Atq -v ON_ERROR_STOP=1 -c "$4"'
        $result = & $Docker @ComposeArgs exec -T postgres sh -ec $check check "${prefix}_DB_PASSWORD" "${prefix}_DB_USER" "${service}_db" $sql 2>$null
        if ($LASTEXITCODE -or $result -ne 't') {
            throw "The dedicated user cannot access or does not own ${service}_db. Check existing PostgreSQL roles and .env; setup will not reset them."
        }
    }
    $sql = 'SELECT PostGIS_Version() IS NOT NULL;'
    $result = & $Docker @ComposeArgs exec -T postgres sh -ec $check check REPORT_DB_PASSWORD REPORT_DB_USER report_db $sql 2>$null
    if ($LASTEXITCODE -or $result -ne 't') { throw 'PostGIS is unavailable in report_db. Restore the extension with your local database administrator.' }
    Write-Host 'Four dedicated PostgreSQL database owners and Report PostGIS verified.'
}

function Initialize-LocalInfrastructure {
    Initialize-DotEnv
    $config = Get-LocalConfiguration
    if (-not $config['REPORT_PHOTO_BUCKET']) { $config['REPORT_PHOTO_BUCKET'] = 'civicsignal-report-photos' }
    if ($config['REPORT_PHOTO_BUCKET'] -cnotmatch '^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$') {
        throw 'REPORT_PHOTO_BUCKET must be a 3–63 character lowercase bucket name using letters, digits or hyphens.'
    }
    Assert-LocalEndpoint $config REPORT_PHOTO_ENDPOINT @('http://127.0.0.1:9000', 'http://localhost:9000')
    Assert-LocalEndpoint $config RABBITMQ_HOST @('127.0.0.1', 'localhost')
    Assert-LocalEndpoint $config RABBITMQ_PORT @('5672')
    Assert-LocalEndpoint $config DB_HOST @('127.0.0.1', 'localhost')
    Assert-LocalEndpoint $config DB_PORT @('5432')
    $python = Get-ProvisioningPython
    Initialize-SigningKeys $config

    $minioImage = & $Docker @ComposeArgs config --images minio 2>$null
    if ($LASTEXITCODE -or -not $minioImage) { throw 'Compose could not resolve the pinned MinIO image. Check docker-compose.yml and .env.' }
    & $Docker image inspect $minioImage *> $null
    if ($LASTEXITCODE) {
        Write-Host 'Building the pinned MinIO image. The first build can take several minutes.'
        Invoke-LocalCompose 'MinIO build failed. Check Docker build networking and access to the pinned upstream source.' @('build', 'minio')
    }
    Invoke-LocalCompose 'Compose startup failed. Check Docker Desktop, occupied infrastructure ports, and docker compose ps. On a fresh machine MinIO needs a network build.' @(
        'up', '-d', '--no-recreate', '--wait', '--wait-timeout', '150')
    Test-ServiceDatabases
    $vars = @{}
    foreach ($name in @('RABBITMQ_USER', 'RABBITMQ_PASSWORD', 'RABBITMQ_HOST', 'RABBITMQ_PORT', 'RABBITMQ_VHOST',
            'MINIO_ROOT_USER', 'MINIO_ROOT_PASSWORD', 'REPORT_PHOTO_BUCKET', 'REPORT_PHOTO_ACCESS_KEY',
            'REPORT_PHOTO_SECRET_KEY', 'AI_MINIO_ACCESS_KEY', 'AI_MINIO_SECRET_KEY')) {
        if ($config[$name]) { $vars[$name] = [string]$config[$name] }
    }
    Invoke-WithEnvironment $vars {
        & $python (Join-Path $Root 'infrastructure/rabbitmq/topology.py') --include-isolated-lanes *> $null
        if ($LASTEXITCODE) {
            throw 'RabbitMQ topology provisioning failed. Check the credentials, vhost and queue compatibility. See infrastructure/rabbitmq/README.md before changing existing queues.'
        }
        Write-Host 'RabbitMQ topology declared (including isolated report-projection and ai-analysis lanes) without removing queues or messages.'
        & $python "$PSScriptRoot/provision_minio.py" | Write-Host
        if ($LASTEXITCODE) { throw 'MinIO provisioning did not complete. See the preceding diagnostic.' }
    }
    $config
}

function Install-AngularDependencies {
    $frontend = Join-Path $Root 'frontend'
    $hash = (Get-FileHash (Join-Path $frontend 'package-lock.json')).Hash
    $stamp = Join-Path $State 'npm-lock.sha256'
    if ((Test-Path -LiteralPath (Join-Path $frontend 'node_modules/@angular/cli/bin/ng.js')) -and
        (Test-Path -LiteralPath $stamp) -and [IO.File]::ReadAllText($stamp) -eq $hash) { return }
    if (Get-NetTCPConnection -LocalPort 4200,4201 -State Listen -ErrorAction SilentlyContinue) {
        throw 'Angular is already listening on port 4200 or 4201. Stop those dev servers before installing locked frontend dependencies.'
    }
    Push-Location $frontend
    try {
        $log = Join-Path $State 'npm-install.log'
        & $Npm ci --no-audit --no-fund *> $log
        if ($LASTEXITCODE) { throw "npm ci failed. Check $log for locked files or registry problems." }
        [IO.File]::WriteAllText($stamp, $hash)
    } finally {
        Pop-Location
    }
}
