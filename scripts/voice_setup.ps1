# Elnazariy ovoz modulini o'rnatish (mikrofon + ovozli javob). Faqat ASCII (PowerShell 5.1 uchun).
# Ishlatish:  powershell -ExecutionPolicy Bypass -File scripts\voice_setup.ps1 [-Models D:\elnazariy-models] [-SttRepo Uzbekswe/uzbek_stt_v1]
param(
    [string]$Models = "",
    [string]$SttRepo = "Uzbekswe/uzbek_stt_v1",
    [string]$Quant = "int8_float16"
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$home2 = if ($env:ELNAZARIY_HOME) { $env:ELNAZARIY_HOME } else { Join-Path $env:USERPROFILE ".elnazariy" }
if (-not $Models) { $Models = Join-Path $home2 "models" }
New-Item -ItemType Directory -Force $Models | Out-Null
$py = Join-Path $root ".venv\Scripts\python.exe"
$tools = Join-Path $root ".voice-tools"

Write-Host "1/4 Ovoz kutubxonalari (faster-whisper, sounddevice, torch CPU, CUDA kutubxonalari)..."
uv pip install -q --python $py torch --index-url https://download.pytorch.org/whl/cpu
uv pip install -q --python $py faster-whisper sounddevice nvidia-cublas-cu12 "nvidia-cudnn-cu12>=9,<10"

Write-Host "2/4 Model o'girish vositalari (.voice-tools)..."
if (-not (Test-Path (Join-Path $tools "Scripts\python.exe"))) { uv venv $tools --python 3.13 -q }
$tpy = Join-Path $tools "Scripts\python.exe"
uv pip install -q --python $tpy torch --index-url https://download.pytorch.org/whl/cpu
uv pip install -q --python $tpy transformers ctranslate2 huggingface_hub

Write-Host "3/4 Nutq modeli: $SttRepo -> $Models\stt-uz ($Quant)..."
& $tpy (Join-Path $root "scripts\voice_convert.py") $SttRepo (Join-Path $Models "stt-uz") $Quant

Write-Host "4/4 Ovozli javob modeli (Silero v5 CIS base, MIT)..."
$sil = Join-Path $Models "silero"
New-Item -ItemType Directory -Force $sil | Out-Null
$pt = Join-Path $sil "v5_cis_base.pt"
if (-not (Test-Path $pt)) { Invoke-WebRequest "https://models.silero.ai/models/tts/ru/v5_cis_base.pt" -OutFile $pt }

if ($Models -ne (Join-Path $home2 "models")) {
    $cfg = Join-Path $home2 "config.toml"
    $line = 'voice_models = "' + ($Models -replace '\\', '/') + '"'
    if ((Test-Path $cfg) -and (Select-String -Path $cfg -Pattern '^voice_models' -Quiet)) {
        (Get-Content $cfg) -replace '^voice_models.*', $line | Set-Content $cfg -Encoding ascii
    } else { Add-Content $cfg $line -Encoding ascii }
}
Write-Host "Tayyor. Serverni qayta ishga tushiring: elnazariy restart"
