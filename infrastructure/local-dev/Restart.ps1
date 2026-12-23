#Requires -Version 7.4
#Requires -PSEdition Core
param(
    [switch]$Infrastructure,
    [switch]$OfflineMaven,
    [switch]$Rebuild
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

& "$PSScriptRoot/Stop.ps1" -Infrastructure:$Infrastructure
& "$PSScriptRoot/Start.ps1" -OfflineMaven:$OfflineMaven -Rebuild:$Rebuild
