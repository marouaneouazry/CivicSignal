#Requires -Version 7.4
#Requires -PSEdition Core
param([switch]$Infrastructure)

. "$PSScriptRoot/LocalDev.ps1"
. "$PSScriptRoot/Applications.ps1"

$lock = Enter-LocalRun
try {
    $names = @($Apps.Keys)
    [array]::Reverse($names)
    foreach ($name in $names) { Stop-ManagedApp $name }
    if ($Infrastructure) {
        Assert-LocalDocker
        Invoke-LocalCompose 'Unable to stop the CivicSignal containers. Verify Docker Desktop and the existing .env.' @('stop')
        Write-Host 'Stopped the Compose services and retained their volumes.'
    } else {
        Write-Host 'Application shutdown complete. Use -Infrastructure to also stop Compose services.'
    }
} finally {
    $lock.Dispose()
}
