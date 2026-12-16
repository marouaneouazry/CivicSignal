#Requires -Version 7.4
#Requires -PSEdition Core
param([switch]$OfflineMaven)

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
    Install-AngularDependencies
    if (-not ((Get-ManagedProcess portal) -and (Get-ManagedProcess dashboard))) { Build-SharedAngular }

    foreach ($name in $Apps.Keys) {
        if (-not (Get-ManagedProcess $name)) {
            if ($name -in @('portal', 'dashboard')) {
                $directory = Join-Path $Root 'frontend'
                $cli = Join-Path $directory 'node_modules/@angular/cli/bin/ng.js'
                Start-ManagedApp $name $Node @("`"$cli`"", 'serve', $name, '--host', '127.0.0.1', '--port', "$($Apps[$name])") $directory @{}
            } else {
                $directory = Join-Path $Root "backend/$name"
                $jar = Build-BackendApp $name $directory -Offline:$OfflineMaven
                Start-ManagedApp $name $Java @('-jar', "`"$jar`"") $directory (Get-AppEnvironment $name $config)
            }
            $started.Add($name)
        }
        Wait-AppReady $name
    }
    Wait-Discovery
    Write-Host 'Portal http://localhost:4200 | Dashboard http://localhost:4201 | Gateway http://localhost:8080'
} catch {
    $started.Reverse()
    foreach ($name in $started) {
        try { Stop-ManagedApp $name } catch { Write-Warning "Could not stop $name. Run Stop.ps1 again and check its logs." }
    }
    throw
} finally {
    $lock.Dispose()
}
