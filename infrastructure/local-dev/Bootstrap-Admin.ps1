#Requires -Version 7.4
#Requires -PSEdition Core
param(
    [switch]$OfflineMaven
)

. "$PSScriptRoot/LocalDev.ps1"
. "$PSScriptRoot/SigningKeys.ps1"
. "$PSScriptRoot/Provision.ps1"
. "$PSScriptRoot/Applications.ps1"

if ([Console]::IsInputRedirected) {
    throw 'Bootstrap-Admin.ps1 requires an interactive terminal so the password can be entered securely with hidden input.'
}

$lock = Enter-LocalRun
try {
    Assert-LocalDocker
    Assert-AppTools
    if (-not (Test-Path -LiteralPath $DotEnv -PathType Leaf)) {
        throw 'Root .env does not exist yet. Run infrastructure/local-dev/Setup.ps1 first.'
    }
    $config = Get-LocalConfiguration
    Initialize-SigningKeys $config
    Invoke-LocalCompose 'Unable to start PostgreSQL for administrator bootstrap. Verify Docker Desktop and .env.' @(
        'up', '-d', '--no-recreate', '--wait', '--wait-timeout', '120', 'postgres')
    Test-ServiceDatabases

    $authDir = Join-Path $Root 'backend/auth-service'
    $jar = Build-BackendApp 'auth-service' $authDir -Offline:$OfflineMaven
    $authEnv = Get-AppEnvironment 'auth-service' $config
    $bootstrapEnv = @{
        AUTH_DB_USER = $authEnv['AUTH_DB_USER']
        AUTH_DB_PASSWORD = $authEnv['AUTH_DB_PASSWORD']
        DB_HOST = if ($authEnv['DB_HOST']) { $authEnv['DB_HOST'] } else { '127.0.0.1' }
        DB_PORT = if ($authEnv['DB_PORT']) { $authEnv['DB_PORT'] } else { '5432' }
        AUTH_JWT_PRIVATE_KEY_LOCATION = $authEnv['AUTH_JWT_PRIVATE_KEY_LOCATION']
        GEMINI_API_KEY = $null
    }

    Write-Host 'Launching CivicSignal Auth Service interactive first-administrator bootstrap (auth_db)...'
    Write-Host 'Password input is hidden. Existing administrator accounts cannot be overwritten.'
    Invoke-WithEnvironment $bootstrapEnv {
        Push-Location -LiteralPath $authDir
        try {
            & $Java -jar $jar 'bootstrap-admin'
            if ($LASTEXITCODE) { throw "Administrator bootstrap exited with code $LASTEXITCODE." }
        } finally {
            Pop-Location
        }
    }
} finally {
    $lock.Dispose()
}
