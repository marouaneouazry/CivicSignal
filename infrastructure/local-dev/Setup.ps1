#Requires -Version 7.4
#Requires -PSEdition Core
param(
    [string]$ModelDir = '',
    [string]$ModelArchive = '',
    [switch]$EnableGemini,
    [switch]$DisableGemini,
    [ValidateSet('', 'MANUAL_APPROVAL', 'ACADEMIC_AUTO')]
    [string]$ExternalProcessingMode = '',
    [switch]$NonInteractive,
    [switch]$SkipMavenBuild,
    [switch]$OfflineMaven,
    [switch]$CheckOnly
)

. "$PSScriptRoot/LocalDev.ps1"
. "$PSScriptRoot/SigningKeys.ps1"
. "$PSScriptRoot/Provision.ps1"
. "$PSScriptRoot/Applications.ps1"

if ($EnableGemini -and $DisableGemini) {
    throw 'Specify either -EnableGemini or -DisableGemini, not both.'
}

$interactive = (-not $NonInteractive) -and (-not [Console]::IsInputRedirected)

function Convert-SecureStringToPlain([Security.SecureString]$Secret) {
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Secret)
    try {
        [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
    }
}

$lock = Enter-LocalRun
try {
    Write-Host '=== CivicSignal One-Time Workstation Setup ==='
    Write-Host "Repository root : $Root"
    Assert-AllPrerequisites

    if ($CheckOnly) {
        Write-Host ''
        if (Test-Path -LiteralPath $DotEnv -PathType Leaf) {
            $cfg = Get-LocalConfiguration
            $configuredDir = [string]$cfg['AI_MODEL_DIR']
            $probeDir = if ($ModelDir) { $ModelDir } elseif ($configuredDir) { $configuredDir } else { $DefaultModelDir }
            $bundle = Test-ModelBundle $probeDir
            if ($bundle.valid) {
                Write-Host "EfficientNet bundle : VERIFIED ($($bundle.modelVersion), $($bundle.verifiedCount) checksummed files, dir=$($bundle.modelDir))"
            } else {
                Write-Warning ("EfficientNet bundle : NOT READY (" + ($bundle.errors -join '; ') + ')')
            }
            $gemEnabled = Test-Truthy $cfg['GEMINI_ENABLED'] $false
            $gemKeySet = (-not [string]::IsNullOrWhiteSpace([string]$cfg['GEMINI_API_KEY'])) -and ([string]$cfg['GEMINI_API_KEY'] -notlike 'replace-*')
            $mode = if ($cfg['AI_EXTERNAL_PROCESSING_MODE']) { [string]$cfg['AI_EXTERNAL_PROCESSING_MODE'] } else { 'MANUAL_APPROVAL' }
            Write-Host "Gemini configuration: enabled=$gemEnabled, keySet=$gemKeySet, model=$($cfg['GEMINI_MODEL'] ?? 'gemini-3.5-flash-lite'), mode=$mode"
        } else {
            Write-Host 'Root .env           : not created yet (run Setup.ps1 without -CheckOnly to generate local credentials).'
            $probeDir = if ($ModelDir) { $ModelDir } else { $DefaultModelDir }
            $bundle = Test-ModelBundle $probeDir
            if ($bundle.valid) {
                Write-Host "EfficientNet bundle : VERIFIED at $probeDir ($($bundle.modelVersion))"
            } else {
                Write-Host "EfficientNet bundle : not found at portable default $probeDir"
            }
        }
        Write-Host 'Check-only diagnostic complete.'
        return
    }

    # 1. Create .env on fresh checkout or safely append missing defaults on existing checkout.
    $createdFreshEnv = Initialize-DotEnv
    if (-not $createdFreshEnv) {
        [void](Sync-DotEnvMissingKeys)
    }
    $config = Get-LocalConfiguration

    # 2. EfficientNet-B0 ONNX model bundle acquisition / verification.
    $envUpdates = [ordered]@{}
    $bundleResult = $null
    if ($ModelArchive) {
        $targetDir = if ($ModelDir) { $ModelDir } else { $DefaultModelDir }
        Write-Host "Importing and verifying EfficientNet-B0 model archive into $targetDir..."
        $bundleResult = Import-ModelArchive -ArchivePath $ModelArchive -DestinationDir $targetDir
        $envUpdates['AI_MODEL_DIR'] = $bundleResult.modelDir
        $envUpdates['AI_VERIFY_CHECKSUMS'] = 'true'
        $envUpdates['AI_FAIL_FAST_ON_MISSING_MODEL'] = 'true'
    } else {
        $candidateDir = if ($ModelDir) {
            $ModelDir
        } elseif (-not [string]::IsNullOrWhiteSpace([string]$config['AI_MODEL_DIR'])) {
            [string]$config['AI_MODEL_DIR']
        } elseif (Test-Path -LiteralPath $DefaultModelDir -PathType Container) {
            $DefaultModelDir
        } else {
            ''
        }

        if (-not $candidateDir -and $interactive) {
            Write-Host ''
            Write-Host 'EfficientNet-B0 ONNX model bundle (kept outside Git):'
            Write-Host "  Portable default path : $DefaultModelDir"
            Write-Host '  Authorized Drive path : MyDrive/CivicSignal/models/classification/v1'
            $entered = (Read-Host 'Enter the extracted model folder path or .zip archive path (press Enter to configure later)').Trim().Trim('"')
            if ($entered) {
                if ((Test-Path -LiteralPath $entered -PathType Leaf) -and ([IO.Path]::GetExtension($entered) -ieq '.zip')) {
                    $bundleResult = Import-ModelArchive -ArchivePath $entered -DestinationDir $DefaultModelDir
                    $envUpdates['AI_MODEL_DIR'] = $bundleResult.modelDir
                    $envUpdates['AI_VERIFY_CHECKSUMS'] = 'true'
                    $envUpdates['AI_FAIL_FAST_ON_MISSING_MODEL'] = 'true'
                } else {
                    $candidateDir = $entered
                }
            }
        }

        if (-not $bundleResult -and $candidateDir) {
            $bundleResult = Test-ModelBundle $candidateDir
            if (-not $bundleResult.valid) {
                throw ("EfficientNet-B0 model bundle at '$candidateDir' failed verification:`n  - " + ($bundleResult.errors -join "`n  - ") +
                    "`nObtain the verified bundle (MyDrive/CivicSignal/models/classification/v1) and re-run Setup.ps1 -ModelDir <path>.")
            }
            if ($ModelDir -or [string]::IsNullOrWhiteSpace([string]$config['AI_MODEL_DIR'])) {
                $envUpdates['AI_MODEL_DIR'] = $bundleResult.modelDir
                $envUpdates['AI_VERIFY_CHECKSUMS'] = 'true'
                $envUpdates['AI_FAIL_FAST_ON_MISSING_MODEL'] = 'true'
            }
        }
    }

    if ($bundleResult -and $bundleResult.valid) {
        Write-Host "EfficientNet-B0 bundle verified: version=$($bundleResult.modelVersion), files=$($bundleResult.verifiedCount), model.onnx SHA-256 confirmed."
    } else {
        Write-Warning "EfficientNet-B0 model bundle is not configured yet. Download MyDrive/CivicSignal/models/classification/v1 to '$DefaultModelDir' (or another local folder) and run: pwsh -NoProfile -File .\infrastructure\local-dev\Setup.ps1 -ModelDir `"$DefaultModelDir`""
    }

    # 3. Optional one-time Gemini API key & external processing mode configuration (never overwrites existing valid key unless asked).
    $existingGeminiKey = [string]$config['GEMINI_API_KEY']
    $hasGeminiKey = (-not [string]::IsNullOrWhiteSpace($existingGeminiKey)) -and ($existingGeminiKey -notlike 'replace-*')
    $existingGeminiEnabled = Test-Truthy $config['GEMINI_ENABLED'] $false
    $existingMode = if ($config['AI_EXTERNAL_PROCESSING_MODE']) { ([string]$config['AI_EXTERNAL_PROCESSING_MODE']).Trim().ToUpperInvariant() } else { 'MANUAL_APPROVAL' }

    if ($DisableGemini) {
        $envUpdates['GEMINI_ENABLED'] = 'false'
        $envUpdates['AI_WORKER_ALLOW_EXTERNAL_GEMINI'] = 'false'
        $envUpdates['DUPLICATE_GEMINI_ENABLED'] = 'false'
        $envUpdates['AI_EXTERNAL_PROCESSING_MODE'] = 'MANUAL_APPROVAL'
        Write-Host 'Gemini provider explicitly disabled (local EfficientNet classification + manual severity fallback active).'
    } else {
        if ($EnableGemini) {
            $envUpdates['GEMINI_ENABLED'] = 'true'
            $envUpdates['AI_WORKER_ALLOW_EXTERNAL_GEMINI'] = 'true'
            if (-not $config['GEMINI_MODEL']) { $envUpdates['GEMINI_MODEL'] = 'gemini-3.5-flash-lite' }
        }
        if ($ExternalProcessingMode) {
            $envUpdates['AI_EXTERNAL_PROCESSING_MODE'] = $ExternalProcessingMode
            if ($ExternalProcessingMode -eq 'ACADEMIC_AUTO') {
                $envUpdates['AI_WORKER_ALLOW_EXTERNAL_GEMINI'] = 'true'
                $envUpdates['DUPLICATE_GEMINI_ENABLED'] = 'true'
            }
        }

        if ($interactive -and -not $hasGeminiKey -and -not $DisableGemini) {
            Write-Host ''
            Write-Host 'Optional Gemini Flash severity & duplicate comparison provider:'
            Write-Host '  CivicSignal runs fully offline with local EfficientNet-B0 + manual severity review when Gemini is disabled.'
            $configureGemini = (Read-Host 'Configure a Gemini API key in ignored root .env now? [y/N]').Trim().ToLowerInvariant()
            if ($configureGemini -in @('y', 'yes', 'o', 'oui')) {
                $secureKey = Read-Host 'Enter GEMINI_API_KEY (hidden input, stored once in ignored root .env)' -AsSecureString
                $plainKey = (Convert-SecureStringToPlain $secureKey).Trim()
                if (-not [string]::IsNullOrWhiteSpace($plainKey)) {
                    $envUpdates['GEMINI_API_KEY'] = $plainKey
                    $envUpdates['GEMINI_ENABLED'] = 'true'
                    $envUpdates['GEMINI_MODEL'] = if ($config['GEMINI_MODEL']) { [string]$config['GEMINI_MODEL'] } else { 'gemini-3.5-flash-lite' }
                    $envUpdates['AI_WORKER_ALLOW_EXTERNAL_GEMINI'] = 'true'
                    $hasGeminiKey = $true

                    if (-not $ExternalProcessingMode) {
                        Write-Host ''
                        Write-Host 'Select external AI processing mode:'
                        Write-Host '  [1] MANUAL_APPROVAL (Safe default) - Local EfficientNet first; requires explicit 3-checkbox manager review before Gemini.'
                        Write-Host '  [2] ACADEMIC_AUTO   (Local academic testing only) - Citizen form asks informed consent for non-sensitive test reports; consented reports run Gemini severity, MAD cost & duplicate comparison automatically.'
                        $modeChoice = (Read-Host 'Choose mode [1/2, default 1]').Trim()
                        if ($modeChoice -eq '2') {
                            $envUpdates['AI_EXTERNAL_PROCESSING_MODE'] = 'ACADEMIC_AUTO'
                            $envUpdates['DUPLICATE_GEMINI_ENABLED'] = 'true'
                        } else {
                            $envUpdates['AI_EXTERNAL_PROCESSING_MODE'] = 'MANUAL_APPROVAL'
                            $envUpdates['DUPLICATE_GEMINI_ENABLED'] = 'false'
                        }
                    }
                    Write-Host 'Saved Gemini configuration securely into ignored root .env (API key never printed or logged).'
                } else {
                    Write-Host 'No key entered; keeping Gemini disabled (local EfficientNet + manual review fallback).'
                }
            } else {
                Write-Host 'Keeping Gemini disabled for now. You can add GEMINI_API_KEY to .env or re-run Setup.ps1 anytime.'
            }
        } elseif ($hasGeminiKey) {
            Write-Host "Preserving existing Gemini configuration (enabled=$($envUpdates['GEMINI_ENABLED'] ?? $existingGeminiEnabled), keySet=True, mode=$($envUpdates['AI_EXTERNAL_PROCESSING_MODE'] ?? $existingMode))."
        }
    }

    if ($envUpdates.Count -gt 0) {
        Set-DotEnvEntries $DotEnv $envUpdates
    }

    # 4. Provision Docker Compose infrastructure, 5 RSA signing keys, DB verification, RabbitMQ topology & MinIO policies.
    $config = Initialize-LocalInfrastructure

    # 5. Prepare Python inference venv, Angular locked deps + shared library, and Maven service JARs idempotently.
    Get-AiPython | Out-Null
    Install-AngularDependencies
    Build-SharedAngular
    if (-not $SkipMavenBuild) {
        Build-AllBackends -Offline:$OfflineMaven
    }

    # 6. Non-destructive first-admin status check and clear next steps.
    $adminCount = Get-AdminAccountCount
    Write-Host ''
    Write-Host 'CivicSignal setup complete.'
    if ($null -eq $adminCount -or $adminCount -eq 0) {
        Write-Host 'Next steps for a fresh installation:'
        Write-Host '  1. Create the first municipal administrator account (interactive, hidden password):'
        Write-Host '       pwsh -NoProfile -File .\infrastructure\local-dev\Bootstrap-Admin.ps1'
        Write-Host '  2. Start the full CivicSignal stack:'
        Write-Host '       pwsh -NoProfile -File .\infrastructure\local-dev\Start.ps1'
    } else {
        Write-Host "Verified existing administrator account(s): $adminCount. Existing database data and credentials preserved."
        Write-Host 'Next step:'
        Write-Host '  pwsh -NoProfile -File .\infrastructure\local-dev\Start.ps1'
    }
} finally {
    $lock.Dispose()
}
