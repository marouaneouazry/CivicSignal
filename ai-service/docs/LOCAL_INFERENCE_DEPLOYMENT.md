# CivicSignal AI — Local Windows Deployment & Model Bundle Transfer Guide

This guide explains how to transfer the verified EfficientNet-B0 ONNX artifact bundle from Google Drive into a Windows development environment and run FastAPI CPU inference locally without PyTorch, a GPU, Gemini, or any external inference API.

> **Security & Git Hygiene:** Never commit `.pt`, `.onnx`, raw images, private citizen photographs, or credentials to Git. All files under `ai-service/models/` (except `README.md`) and `.env` are gitignored.

## 1. Prerequisite: Re-export Verified ONNX Bundle in Google Colab

Before downloading from Google Drive, ensure you have executed the updated `ORT_ENABLE_EXTENDED` export step (Issue #20 PR #65) in Google Colab without retraining or re-evaluating the held-out test set:

- Source Drive folder: `/content/drive/MyDrive/CivicSignal/models/classification/v1`
- Required files for FastAPI runtime:
  1. `model.onnx`
  2. `class_mapping.json`
  3. `preprocessing.json`
  4. `model_metadata.json` (confirm `onnx_parity.passed == true`, `onnx_parity.graph_optimization_level == "ORT_ENABLE_EXTENDED"`, `inference_contract.temperature_scaling == 1.90588`, `inference_contract.recommended_confidence_threshold == 0.4`)
  5. `artifact_checksums.sha256`
- Reference artifacts (optional locally, keep in Drive backup): `best_model.pt`, `dataset_manifest_checksums.json`, `evaluation_metrics.json`, `MODEL_CARD.md`.

## 2. Transfer the Bundle from Google Drive to Windows

Choose one of two secure local storage paths (both stay completely outside Git):

- **Option A (recommended external directory):** `C:\CivicSignal\models\classification\v1`
- **Option B (gitignored repo folder):** `<repo>\ai-service\models\classification\v1`

Steps:
1. Open Google Drive in your browser and navigate to `MyDrive/CivicSignal/models/classification/v1`.
2. Download the folder (Google Drive downloads a `.zip` archive) or sync via Google Drive for Desktop.
3. Extract the files into `C:\CivicSignal\models\classification\v1` (PowerShell example):

```powershell
$TargetDir = "C:\CivicSignal\models\classification\v1"
New-Item -ItemType Directory -Force -Path $TargetDir | Out-Null
Expand-Archive -Path "$env:USERPROFILE\Downloads\v1-*.zip" -DestinationPath $TargetDir -Force
Get-ChildItem -Path $TargetDir -File | Select-Object Name, Length
```

4. Restrict NTFS permissions on the external model directory to your Windows user account (optional hardening):

```powershell
icacls "C:\CivicSignal\models\classification\v1" /inheritance:r /grant:r "${env:USERNAME}:(OI)(CI)F"
```

## 3. Verify SHA-256 Checksums Before Starting FastAPI

Run this PowerShell verification against `artifact_checksums.sha256` to confirm zero download corruption:

```powershell
$ModelDir = "C:\CivicSignal\models\classification\v1"
$failed = $false
Get-Content (Join-Path $ModelDir "artifact_checksums.sha256") | ForEach-Object {
    if ($_ -match '^([0-9a-fA-F]{64})\s+(.+)$') {
        $expected = $matches[1].ToLower()
        $file = Join-Path $ModelDir $matches[2].Trim()
        if (-not (Test-Path $file)) {
            Write-Error "MISSING: $file"
            $failed = $true
        } else {
            $actual = (Get-FileHash -Algorithm SHA256 -Path $file).Hash.ToLower()
            if ($actual -ne $expected) {
                Write-Error "CHECKSUM MISMATCH: $($matches[2])"
                $failed = $true
            } else {
                Write-Host "OK: $($matches[2])"
            }
        }
    }
}
if ($failed) { exit 1 }
```

> Note: FastAPI also re-verifies `artifact_checksums.sha256` automatically on startup whenever `AI_VERIFY_CHECKSUMS=true` (the default).

## 4. Install CPU Runtime Dependencies & Configure Environment Securely

From `<repo>\ai-service` (Python 3.12):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Set environment variables in your shell (or local ignored `.env`; never commit credentials):

```powershell
$env:AI_MODEL_DIR = "C:\CivicSignal\models\classification\v1"
$env:AI_VERIFY_CHECKSUMS = "true"
$env:AI_FAIL_FAST_ON_MISSING_MODEL = "true"

# Optional: enable private MinIO photo reads for POST /ai/classify (read-only Report photo principal)
# $env:AI_MINIO_ENABLED = "true"
# $env:AI_MINIO_ENDPOINT = "http://127.0.0.1:9000"
# $env:AI_MINIO_BUCKET = "civicsignal-report-photos"
# $env:AI_MINIO_ACCESS_KEY = "<dedicated-readonly-minio-access-key>"
# $env:AI_MINIO_SECRET_KEY = "<dedicated-readonly-minio-secret-key>"
```

## 5. Start FastAPI and Verify Real Model Inference

Start the AI service bound to loopback (`127.0.0.1:8000`):

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In a second PowerShell terminal, verify liveness, readiness, loaded model metadata, and real CPU inference:

```powershell
# 1. Liveness (always 200)
Invoke-RestMethod -Uri "http://127.0.0.1:8000/ai/health"

# 2. Readiness (200 only when checksums, schema, and ONNX CPU session passed startup checks)
Invoke-RestMethod -Uri "http://127.0.0.1:8000/ai/ready"

# 3. Loaded model version, temperature (1.90588), confidence threshold (0.4), ORT_ENABLE_EXTENDED
Invoke-RestMethod -Uri "http://127.0.0.1:8000/ai/models" | ConvertTo-Json -Depth 6

# 4. Direct local classification test with 1..5 test photos (using curl.exe)
curl.exe -sS -X POST "http://127.0.0.1:8000/ai/classify/upload" `
  -F "photos=@C:\path\to\sample_pothole.jpg;type=image/jpeg"
```

Verify in the response:
- `modelVersion` equals `"efficientnet_b0_cls_v1"`
- `runtime.executionProvider` equals `"CPUExecutionProvider"` and `runtime.graphOptimizationLevel` equals `"ORT_ENABLE_EXTENDED"`
- `runtime.temperatureScaling` equals `1.90588` and `routing.confidenceThreshold` equals `0.4`
- `predictedSeverity` is `null` and `severityFallback.requiresManualReview` is `true` (severity is not fabricated)
- `routing.autoRejectReport` is `false`

## 6. Known Limitations Before Production Rollout

- **Dataset bias:** `WASTE` has source-bias warnings from public dataset composition.
- **Limited streetlight test sample:** Held-out `STREETLIGHT` evaluation contains only `35` images from a single dataset source (`Damaged Lights` unaugmented fork v2).
- **Moroccan urban image validation pending:** The model has **not** yet been validated on real Moroccan citizen submissions. Collect and evaluate an independent Moroccan urban test set before enabling automated triage in production.
