# Elnazariy o'rnatuvchisi (Windows PowerShell 5.1+). Fayl faqat ASCII: PS 5.1 BOM'siz UTF-8 ni buzadi.
#   powershell -ExecutionPolicy Bypass -File scripts\install.ps1 [-SkipModels] [-OnlyShortcuts]
# Qiladi: .venv + paketlar, Ollama modellari, `elnazariy` buyrug'i (PATH), Start menyu va ish stoli yorliqlari.
param([switch]$SkipModels, [switch]$OnlyShortcuts)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$home2 = Join-Path $env:USERPROFILE ".elnazariy"
$bin = Join-Path $home2 "bin"
Write-Host "Elnazariy o'rnatilmoqda: $root" -ForegroundColor Magenta

function New-Shortcut($path, $target, $arguments, $workdir, $description) {
    $shell = New-Object -ComObject WScript.Shell
    $lnk = $shell.CreateShortcut($path)
    $lnk.TargetPath = $target
    $lnk.Arguments = $arguments
    $lnk.WorkingDirectory = $workdir
    $lnk.Description = $description
    $lnk.IconLocation = (Join-Path $root "elnazariy\assets\elnazariy.ico") + ",0"
    $lnk.Save()
}

function Install-Shortcuts {
    $pyw = Join-Path $root ".venv\Scripts\pythonw.exe"
    $shim = Join-Path $bin "elnazariy.cmd"
    $work = if (Test-Path "D:\Projects") { "D:\Projects" } else { $env:USERPROFILE }
    $menu = Join-Path ([Environment]::GetFolderPath("Programs")) "Elnazariy"
    $desk = [Environment]::GetFolderPath("Desktop")
    New-Item -ItemType Directory -Force -Path $menu | Out-Null
    $old = Join-Path ([Environment]::GetFolderPath("Programs")) "Elnazariy.lnk"
    if (Test-Path $old) { Remove-Item $old -Force }

    # 1) ilova oynasi
    foreach ($p in @((Join-Path $menu "Elnazariy.lnk"), (Join-Path $desk "Elnazariy.lnk"))) {
        New-Shortcut $p $pyw "-P -m elnazariy.launcher app" $env:USERPROFILE "Elnazariy - shaxsiy oflayn AI agent (ilova)"
    }
    # 2) terminal (Claude Code kabi). wt.exe EMAS: foydalanuvchi profili administrator sifatida ochilishi
    #    mumkin (sinovda shunday bo'ldi) - agent hech qachon admin huquqi bilan ishlamasin.
    $psCmd = "-NoLogo -NoExit -Command `"`$Host.UI.RawUI.WindowTitle='Elnazariy'; & '$shim' --no-gui`""
    foreach ($p in @((Join-Path $menu "Elnazariy Terminal.lnk"), (Join-Path $desk "Elnazariy Terminal.lnk"))) {
        New-Shortcut $p "powershell.exe" $psCmd $work "Elnazariy terminalda"
    }
    # 3) o'chirish
    New-Shortcut (Join-Path $menu "Elnazariy - O'chirish.lnk") $pyw "-P -m elnazariy.launcher stop" $env:USERPROFILE "Elnazariy serverini to'xtatish va xotirani bo'shatish"
    Write-Host "  Start menyu: $menu (Elnazariy, Elnazariy Terminal, O'chirish)"
    Write-Host "  Ish stoli: Elnazariy, Elnazariy Terminal"
}

if ($OnlyShortcuts) { Install-Shortcuts; exit 0 }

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

# 5) Yorliqlar
Write-Host "[5/5] Yorliqlar yaratilmoqda..."
Install-Shortcuts
Write-Host "`nTayyor! YANGI PowerShell oynasini oching va yozing:  elnazariy" -ForegroundColor Green
Write-Host "(Oldin ochilgan oynalar yangi PATH ni ko'rmaydi - ularni yopib qayta oching.)"
Write-Host "Ilova: Start menyu -> Elnazariy. Terminal: Elnazariy Terminal. O'chirish: elnazariy stop"
