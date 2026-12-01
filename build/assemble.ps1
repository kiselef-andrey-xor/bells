# assemble.ps1 — сборка portable-VLC в папку dist\BellsPlayer\vlc
# Скачивает ОФИЦИАЛЬНЫЙ zip-архив win64 VLC с videolan.org и разворачивает
# только необходимые компоненты (~150 МБ вместо ~300).
#
# Почему zip, а не 7z: zip распаковывается штатным Expand-Archive,
# поэтому не требует установки 7-Zip/chocolatey на машине сборки
# (ранняя версия скрипта падала на этом шаге: 7z распаковывал архив
# не в ту структуру, Copy-Item не находил plugins\).
#
# Запуск: powershell -ExecutionPolicy Bypass -File build\assemble.ps1
param(
    [string]$VlcVersion = "3.0.21",
    [string]$WorkDir = "$PSScriptRoot\vlc_tmp"
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 3.0
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

# Официальный zip с videolan.org. SHA-256 сверены с файлами,
# реально скачанными с videolan.org (3.0.21 — 27.11.2026, длина
# 77 665 682 байта). Новую версию добавляйте в $Sha256ByVersion,
# иначе скрипт откажется собирать незнакомый архив.
$url = "https://download.videolan.org/pub/videolan/vlc/$VlcVersion/win64/vlc-$VlcVersion-win64.zip"
$Sha256ByVersion = @{
    "3.0.21" = "a0b7ec02b50adf6417eed014fb8df50af39690505a4225b85b3dc2ed17d14843"
}
if (-not $Sha256ByVersion.ContainsKey($VlcVersion)) {
    Write-Host "ОШИБКА: неизвестная версия VLC $VlcVersion — нет SHA-256." -ForegroundColor Red
    Write-Host "Добавьте хеш архива в `$Sha256ByVersion в build\assemble.ps1"
    exit 1
}
$sha256 = $Sha256ByVersion[$VlcVersion]
$arch = Join-Path $WorkDir "vlc.zip"
$dst = Join-Path $PSScriptRoot "..\dist\BellsPlayer\vlc"
$rootDir = "vlc-$VlcVersion"   # ожидаемая корневая папка внутри архива

Write-Host "== BellsPlayer: сборка portable-VLC $VlcVersion ==" -ForegroundColor Cyan

New-Item -ItemType Directory -Force -Path $WorkDir | Out-Null
New-Item -ItemType Directory -Force -Path (Split-Path $dst) | Out-Null

if (Test-Path $dst) {
    Write-Host "VLC уже собран: $dst (пропуск). Удалите папку для пересборки."
    exit 0
}

# --- 1. Скачивание с повтором и проверкой SHA-256 ----------------------
function Get-VlcArchive {
    param($Url, $OutFile, $Expected)
    foreach ($attempt in 1..3) {
        if (Test-Path $OutFile) { Remove-Item $OutFile -Force }
        Write-Host "Скачиваю (попытка $attempt/3): $Url"
        try {
            Invoke-WebRequest -Uri $Url -OutFile $OutFile -UseBasicParsing
        } catch {
            Write-Host "  скачивание не удалось: $($_.Exception.Message)" -ForegroundColor Yellow
            continue
        }
        $size = (Get-Item $OutFile).Length
        if ($size -lt 10MB) {
            Write-Host "  подозрительно малый файл ($([math]::Round($size/1MB,1)) МБ) — повтор" -ForegroundColor Yellow
            continue
        }
        $actual = (Get-FileHash -Algorithm SHA256 $OutFile).Hash.ToLowerInvariant()
        if ($actual -ne $Expected) {
            Write-Host "  SHA-256 не совпал ($actual) — повтор" -ForegroundColor Yellow
            continue
        }
        Write-Host "Скачано и проверено: $([math]::Round($size/1MB)) МБ, SHA-256 OK"
        return $true
    }
    return $false
}

if (-not (Get-VlcArchive -Url $url -OutFile $arch -Expected $sha256)) {
    Write-Host "ОШИБКА: не удалось скачать корректный архив VLC за 3 попытки." -ForegroundColor Red
    Write-Host "Проверьте интернет или скачайте вручную $url"
    Write-Host "и положите в $arch"
    exit 1
}

# --- 2. Распаковка (штатный Expand-Archive, 7-Zip НЕ нужен) ------------
$tmp_extract = Join-Path $WorkDir "extracted"
if (Test-Path $tmp_extract) { Remove-Item $tmp_extract -Recurse -Force }
Write-Host "Распаковываю…"
Expand-Archive -LiteralPath $arch -DestinationPath $tmp_extract

# Проверяем структуру: ждём vlc-<версия>\libvlc.dll
$vlcRoot = Get-ChildItem $tmp_extract -Directory |
    Where-Object { Test-Path (Join-Path $_.FullName "libvlc.dll") } |
    Select-Object -First 1
if (-not $vlcRoot) {
    # запасной вариант: libvlc.dll лежит прямо в extracted\
    if (Test-Path (Join-Path $tmp_extract "libvlc.dll")) {
        $vlcRoot = Get-Item $tmp_extract
    }
}
if (-not $vlcRoot) {
    Write-Host "ОШИБКА: в архиве нет ожидаемой структуры ($rootDir\libvlc.dll)." -ForegroundColor Red
    Write-Host "Содержимое распаковки:"
    Get-ChildItem $tmp_extract | ForEach-Object { Write-Host "  $($_.Name)" }
    exit 1
}
$pluginsDir = Join-Path $vlcRoot.FullName "plugins"
if (-not (Test-Path $pluginsDir)) {
    Write-Host "ОШИБКА: нет папки plugins в $($vlcRoot.FullName)" -ForegroundColor Red
    exit 1
}
Write-Host "Найден VLC: $($vlcRoot.FullName)"

# --- 3. Копирование нужного -------------------------------------------
# libvlc.dll, libvlccore.dll, plugins/ — минимальный рабочий набор
New-Item -ItemType Directory -Force -Path $dst | Out-Null
Copy-Item (Join-Path $vlcRoot.FullName "*.dll") $dst
Copy-Item $pluginsDir $dst -Recurse
foreach ($sub in @("locale", "lua")) {
    $p = Join-Path $vlcRoot.FullName $sub
    if (Test-Path $p) { Copy-Item $p $dst -Recurse }
}

# --- 4. Финальная проверка ---------------------------------------------
$libvlc = Join-Path $dst "libvlc.dll"
$libvlccore = Join-Path $dst "libvlccore.dll"
$dstPlugins = Join-Path $dst "plugins"
foreach ($check in @($libvlc, $libvlccore, $dstPlugins)) {
    if (-not (Test-Path $check)) {
        Write-Host "ОШИБКА: не найден $check — сборка VLC неполна" -ForegroundColor Red
        exit 1
    }
}
Write-Host "Готово: $dst ($([math]::Round((Get-ChildItem $dst -Recurse | Measure-Object Length -Sum).Sum / 1MB)) МБ)" -ForegroundColor Green
