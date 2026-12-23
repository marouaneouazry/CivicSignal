#Requires -Version 7.4
#Requires -PSEdition Core

. "$PSScriptRoot/LocalDev.ps1"
. "$PSScriptRoot/SigningKeys.ps1"
. "$PSScriptRoot/Provision.ps1"

$lock = Enter-LocalRun
try {
    Assert-LocalDocker
    Assert-AppTools
    Initialize-LocalInfrastructure | Out-Null
    Get-AiPython | Out-Null
    Install-AngularDependencies
    Write-Host 'Setup complete. Run infrastructure/local-dev/Start.ps1 to launch the applications.'
} finally {
    $lock.Dispose()
}
