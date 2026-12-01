# get_python.ps1 — portable Python для сборки (без установки в систему)
# Скачивает ОФИЦИАЛЬНЫЙ nuget-пакет Python (публикует Python Software
# Foundation, это тот же python.org-билд) и распаковывает его в build\python.
# Это обычный zip: НЕ нужны права администратора, НЕ меняются PATH,
# реестр и ассоциации — на ноутбуке ничего не устанавливается.
#
# Почему это нужно: колёса PyQt6 до 6.12.1 сломаны на Python 3.14+
# (см. шаг 3/6 в build.bat), а на ноутбуках пользователей стоит разный
# Python (или его нет вовсе). Скачивая СВОЙ Python известной версии
# (3.14.10), сборка перестаёт зависеть от того, что установлено на
# конкретной машине.
#
# Запуск: powershell -ExecutionPolicy Bypass -File build\get_python.ps1
param(
    [string]$Version = "3.14.10",
    [string]$TargetDir = "$PSScriptRoot\python",
    [string]$WorkDir = "$PSScriptRoot\py_tmp"
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 3.0
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

# Два официальных источника: nuget.org (редиректит на CDN) и прямой
# flatcontainer. SHA-256 обоих совпадает (проверено повторным
# скачиванием), поэтому один словарь хешей.
$UrlsByVersion = @{
    "3.14.10" = @(
        "https://www.nuget.org/api/v2/package/python/3.14.10",
        "https://api.nuget.org/v3-flatcontainer/python/3.14.10/python.3.14.10.nupkg"
    )
}
$Sha256ByVersion = @{
    "3.14.10" = "f54ba67c9951c3d773ea47d2bb095150c037c399f0423a968bcda22809241784"
}
if (-not $Sha256ByVersion.ContainsKey($Version)) {
    Write-Host "ОШИБКА: неизвестная версия Python $Version — нет SHA-256." -ForegroundColor Red
    Write-Host "Добавьте URL и хеш в `$UrlsByVersion / `$Sha256ByVersion в build\get_python.ps1"
    exit 1
}
$urls = $UrlsByVersion[$Version]
$sha256 = $Sha256ByVersion[$Version]
$zip = Join-Path $WorkDir "python.zip"   # .zip: Expand-Archive требует это расширение

Write-Host "== BellsPlayer: portable Python $Version ==" -ForegroundColor Cyan

# Уже распакован ранее? (build\python переживает повторные сборки)
$pyexe = Join-Path $TargetDir "python.exe"
if ((Test-Path $pyexe) -and (Test-Path (Join-Path $TargetDir "Lib"))) {
    Write-Host "Python уже на месте: $TargetDir (пропуск)."
    exit 0
}

New-Item -ItemType Directory -Force -Path $WorkDir | Out-Null

function Test-FileHash {
    param($Path, $Expected)
    if (-not (Test-Path $Path)) { return $false }
    $actual = (Get-FileHash -Algorithm SHA256 $Path).Hash.ToLowerInvariant()
    return ($actual -eq $Expected)
}

function Get-PythonPackage {
    param($Urls, $OutFile, $Expected)
    if (Test-FileHash -Path $OutFile -Expected $Expected) {
        Write-Host "Пакет уже скачан ранее, SHA-256 OK."
        return $true
    }
    foreach ($url in $Urls) {
        foreach ($attempt in 1..3) {
            if (Test-Path $OutFile) { Remove-Item $OutFile -Force }
            Write-Host "Скачиваю (попытка $attempt/3): $url"
            try {
                Invoke-WebRequest -Uri $url -OutFile $OutFile -UseBasicParsing
            } catch {
                Write-Host "  не удалось: $($_.Exception.Message)" -ForegroundColor Yellow
                continue
            }
            $size = (Get-Item $OutFile).Length
            if ($size -lt 10MB) {
                Write-Host "  подозрительно малый файл ($([math]::Round($size/1MB,1)) МБ) — повтор" -ForegroundColor Yellow
                continue
            }
            if (-not (Test-FileHash -Path $OutFile -Expected $Expected)) {
                Write-Host "  SHA-256 не совпал — повтор" -ForegroundColor Yellow
                continue
            }
            Write-Host "Скачано и проверено: $([math]::Round($size/1MB,1)) МБ, SHA-256 OK."
            return $true
        }
    }
    return $false
}

if (-not (Get-PythonPackage -Urls $urls -OutFile $zip -Expected $sha256)) {
    Write-Host "ОШИБКА: не удалось скачать Python за 3 попытки с каждого источника." -ForegroundColor Red
    Write-Host "Проверьте интернет либо установите Python 3.11-3.15 с python.org"
    Write-Host "и запустите build.bat снова."
    exit 1
}

# Распаковка: nupkg = zip, нужное лежит в tools\
$extract = Join-Path $WorkDir "extracted"
if (Test-Path $extract) { Remove-Item $extract -Recurse -Force }
Write-Host "Распаковываю…"
Expand-Archive -LiteralPath $zip -DestinationPath $extract
$tools = Join-Path $extract "tools"
if (-not (Test-Path (Join-Path $tools "python.exe"))) {
    Write-Host "ОШИБКА: в пакете нет tools\python.exe — неожиданная структура." -ForegroundColor Red
    exit 1
}
if (Test-Path $TargetDir) { Remove-Item $TargetDir -Recurse -Force }
New-Item -ItemType Directory -Force -Path $TargetDir | Out-Null
Copy-Item (Join-Path $tools "*") $TargetDir -Recurse -Force
Remove-Item $extract -Recurse -Force

# Финальная проверка: файлы на месте
foreach ($p in @(
    $pyexe,
    (Join-Path $TargetDir "Lib"),
    (Join-Path $TargetDir "Lib\site-packages\pip"),
    (Join-Path $TargetDir "Lib\venv")
)) {
    if (-not (Test-Path $p)) {
        Write-Host "ОШИБКА: не найден $p — распаковка неполна." -ForegroundColor Red
        exit 1
    }
}
if ($env:OS -eq "Windows_NT") {
    try {
        $out = & $pyexe --version 2>&1
        if ($LASTEXITCODE -ne 0) { throw "код выхода $LASTEXITCODE" }
        Write-Host "Проверка запуска: $out"
    } catch {
        Write-Host "ОШИБКА: python.exe не запускается ($($_.Exception.Message))." -ForegroundColor Red
        exit 1
    }
} else {
    # сборка скрипта проверяется на Linux — там exe не запустить
    Write-Host "(не Windows — запуск python.exe пропущен)"
}
Write-Host "Готово: $TargetDir ($([math]::Round((Get-ChildItem $TargetDir -Recurse | Measure-Object Length -Sum).Sum / 1MB)) МБ)" -ForegroundColor Green
