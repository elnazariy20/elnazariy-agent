# Elnazariy o'rnatuvchisi (Windows PowerShell 5.1+). Fayl faqat ASCII: PS 5.1 BOM'siz UTF-8 ni buzadi.
#   powershell -ExecutionPolicy Bypass -File scripts\install.ps1 [-SkipModels]
# Qiladi: .venv + paketlar, Ollama modellari, `elnazariy` buyrug'i (PATH), Start menyu va ish stoli yorlig'i.
param([switch]$SkipModels)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$home2 = Join-Path $env:USERPROFILE ".elnazariy"
$bin = Join-Path $home2 "bin"
Write-Host "Elnazariy o'rnatilmoqda: $root" -ForegroundColor Magenta

# 1) Python muhiti
$venvPy = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    Write-Host "[1/5] .venv yaratilmoqda (Python 3.11+)..."
    & py -3.13 -m venv (Join-Path $root ".venv")
    if ($LASTEXITCODE -ne 0) { & py -3.12 -m venv (Join-Path $root ".venv") }
    if ($LASTEXITCODE -ne 0) { throw "Python 3.11+ topilmadi. python.org dan Python 3.12/3.13 o'rnating." }
}
Write-Host "[2/5] Paketlar o'rnatilmoqda (internet bir marta kerak)..."
& $venvPy -m pip install -q --upgrade pip
& $venvPy -m pip install -q -e $root
if ($LASTEXITCODE -ne 0) { throw "pip install xatosi" }

# 2) Ollama modellari
if (-not $SkipModels) {
    Write-Host "[3/5] Ollama modellari tekshirilmoqda..."
    if (Get-Command ollama -ErrorAction SilentlyContinue) {
        $list = (& ollama list) -join "`n"
        foreach ($m in @("qwen3.5:4b", "nomic-embed-text")) {
            if ($list -notmatch [regex]::Escape($m)) { Write-Host "  yuklanmoqda: $m"; & ollama pull $m }
            else { Write-Host "  bor: $m" }
        }
    } else { Write-Warning "Ollama topilmadi - https://ollama.com dan o'rnating." }
} else { Write-Host "[3/5] Modellar o'tkazib yuborildi" }

# 3) Ma'lumot papkalari
Write-Host "[4/5] Papkalar: $home2"
foreach ($d in @($home2, $bin, "$home2\tools", "$home2\skills", "$home2\index")) {
    New-Item -ItemType Directory -Force -Path $d | Out-Null
}

# 4) `elnazariy` buyrug'i - faqat shim papkasi PATH'ga qo'shiladi (venv python'i tizim python'ini to'smasin)
$exe = Join-Path $root ".venv\Scripts\elnazariy.exe"
$shim = "@echo off`r`n`"$exe`" %*`r`n"
[IO.File]::WriteAllText((Join-Path $bin "elnazariy.cmd"), $shim, (New-Object Text.ASCIIEncoding))
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
$parts = @($userPath -split ";" | Where-Object { $_ -ne "" })
if ($parts -notcontains $bin) {
    [Environment]::SetEnvironmentVariable("Path", (($parts + $bin) -join ";"), "User")
    Write-Host "  PATH ga qo'shildi: $bin"
} else { Write-Host "  PATH da bor: $bin" }

# 5) Yorliqlar (ilova oynasi)
Write-Host "[5/5] Yorliqlar yaratilmoqda..."
$pyw = Join-Path $root ".venv\Scripts\pythonw.exe"
$shell = New-Object -ComObject WScript.Shell
$targets = @(
    (Join-Path ([Environment]::GetFolderPath("Programs")) "Elnazariy.lnk"),
    (Join-Path ([Environment]::GetFolderPath("Desktop")) "Elnazariy.lnk")
)
foreach ($lnkPath in $targets) {
    $lnk = $shell.CreateShortcut($lnkPath)
    $lnk.TargetPath = $pyw
    $lnk.Arguments = "-m elnazariy.launcher app"
    $lnk.WorkingDirectory = $env:USERPROFILE
    $lnk.Description = "Elnazariy - shaxsiy oflayn AI agent"
    $lnk.Save()
}
Write-Host "`nTayyor! Yangi PowerShell oynasini oching va yozing:  elnazariy" -ForegroundColor Green
Write-Host "Ilova: Start menyu yoki ish stolidagi 'Elnazariy' yorlig'i."
