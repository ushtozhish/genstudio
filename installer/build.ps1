<#
  Сборка установщика GenStudio на Windows (GitHub Actions windows-latest или локально).
  Делает то же, что installer/build.sh на Linux, с тем же genstudio.nsi.

    pwsh -File installer/build.ps1 [-Version 1.0.0]

  Нужно: Python 3 (pip-пакеты pillow и ziglang ставятся сами), NSIS 3 (makensis; если нет — choco install nsis),
  7-Zip (7z.exe — есть на образах GitHub; иначе ставится через choco).
  Результат: dist\GenStudio-Setup.exe и dist\GenStudio-Setup.zip
#>
param([string]$Version = '1.0.0')
$ErrorActionPreference = 'Stop'

$Here  = $PSScriptRoot
$Root  = (Resolve-Path (Join-Path $Here '..')).Path
$Dist  = Join-Path $Root 'dist'
$Build = Join-Path $Root 'build\installer'
$Stage = Join-Path $Build 'stage'
$Cache = Join-Path $Root 'build\cache'

function Log($m) { Write-Host "==> $m" -ForegroundColor Cyan }

if (Test-Path $Build) { Remove-Item $Build -Recurse -Force }
New-Item -ItemType Directory -Force -Path $Stage, $Cache, $Dist | Out-Null

# ---------------------------------------------------------------- инструменты
$py = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $py) { throw 'Нужен Python 3 в PATH' }
& $py -m pip install --upgrade --quiet pillow ziglang
if ($LASTEXITCODE -ne 0) { throw 'pip install pillow ziglang не удался' }

$makensis = $null
foreach ($c in @("${env:ProgramFiles(x86)}\NSIS\makensis.exe", "$env:ProgramFiles\NSIS\makensis.exe")) { if (Test-Path $c) { $makensis = $c; break } }
if (-not $makensis) { $cmd = Get-Command makensis -ErrorAction SilentlyContinue; if ($cmd) { $makensis = $cmd.Source } }
if (-not $makensis) {
    Log 'NSIS не найден — ставлю через Chocolatey'
    choco install nsis -y --no-progress | Out-Host
    foreach ($c in @("${env:ProgramFiles(x86)}\NSIS\makensis.exe", "$env:ProgramFiles\NSIS\makensis.exe")) { if (Test-Path $c) { $makensis = $c; break } }
}
if (-not $makensis) { throw 'makensis не найден' }
Log ("makensis: {0} ({1})" -f $makensis, (& $makensis /VERSION))

$sevenZip = $null
foreach ($c in @("$env:ProgramFiles\7-Zip\7z.exe", "${env:ProgramFiles(x86)}\7-Zip\7z.exe")) { if (Test-Path $c) { $sevenZip = $c; break } }
if (-not $sevenZip) { choco install 7zip -y --no-progress | Out-Host; $sevenZip = "$env:ProgramFiles\7-Zip\7z.exe" }

# ---------------------------------------------------------------- 7za.exe x64
$sza = Join-Path $Cache '7za.exe'
if (-not (Test-Path $sza)) {
    Log 'Скачиваю 7-Zip extra (x64 7za.exe)'
    $r = Invoke-WebRequest -Uri 'https://github.com/ip7z/7zip/releases/latest/download/7zr.exe' -Method Head -MaximumRedirection 0 -SkipHttpErrorCheck -ErrorAction SilentlyContinue
    $loc = [string]($r.Headers['Location'] | Select-Object -First 1)
    if ($loc -notmatch '/releases/download/([^/]+)/7zr\.exe') { throw "не удалось узнать версию 7-Zip: $loc" }
    $tag = $Matches[1]; $ver = $tag -replace '\.', ''
    $extra = Join-Path $Cache '7z-extra.7z'
    Invoke-WebRequest -Uri "https://github.com/ip7z/7zip/releases/download/$tag/7z$ver-extra.7z" -OutFile $extra
    & $sevenZip x -y "-o$Cache\7z-extra" $extra 'x64\7za.exe' | Out-Null
    Copy-Item "$Cache\7z-extra\x64\7za.exe" $sza
}
Copy-Item $sza (Join-Path $Stage '7za.exe')

# ---------------------------------------------------------------- иконка
Log 'Иконка'
& $py -I (Join-Path $Here 'make_icon.py') $Stage | Out-Null
$ui = Join-Path $Root 'genstudio\ui'
if (Test-Path (Join-Path $Root 'genstudio')) {
    New-Item -ItemType Directory -Force -Path $ui | Out-Null
    if (-not (Test-Path "$ui\icon.png")) { Copy-Item "$Stage\GenStudio.png" "$ui\icon.png" }
    if (-not (Test-Path "$ui\icon.ico")) { Copy-Item "$Stage\GenStudio.ico" "$ui\icon.ico" }
}

# ---------------------------------------------------------------- запускатель
Log 'GenStudio.exe (zig cc)'
$lb = Join-Path $Build 'launcher'
New-Item -ItemType Directory -Force -Path $lb | Out-Null
Copy-Item "$Here\launcher\launcher.c", "$Here\launcher\launcher.rc", "$Here\launcher\launcher.manifest", "$Stage\GenStudio.ico" $lb
$v = $Version.Split('.')
@"
#define VER_MAJOR $($v[0])
#define VER_MINOR $($v[1])
#define VER_PATCH $($v[2])
#define VER_STRING "$Version"
"@ | Set-Content -Encoding ascii "$lb\version.h"
Push-Location $lb
try {
    & $py -m ziglang cc -target x86_64-windows-gnu -O2 -s -municode '-Wl,--subsystem,windows' -o GenStudio.exe launcher.c launcher.rc -lshell32 -luser32
    if ($LASTEXITCODE -ne 0) { throw 'сборка GenStudio.exe не удалась' }
} finally { Pop-Location }
Copy-Item "$lb\GenStudio.exe" "$Stage\GenStudio.exe"

# ---------------------------------------------------------------- engine_setup.ps1 (UTF-8 с BOM, CRLF)
$txt = [IO.File]::ReadAllText("$Here\engine_setup.ps1", [Text.Encoding]::UTF8)
$txt = ($txt -replace "`r`n", "`n") -replace "`n", "`r`n"
[IO.File]::WriteAllText("$Stage\engine_setup.ps1", $txt, (New-Object Text.UTF8Encoding($true)))

# ---------------------------------------------------------------- приложение
if (-not (Test-Path "$Root\genstudio\__init__.py")) { throw 'нет пакета genstudio' }
Log 'Копирую пакет genstudio'
& robocopy "$Root\genstudio" "$Stage\app\genstudio" /E /XD __pycache__ .pytest_cache /XF *.pyc *.pyo *.part /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy: код $LASTEXITCODE" }
$global:LASTEXITCODE = 0

# ---------------------------------------------------------------- makensis
Log 'makensis'
$out = Join-Path $Dist 'GenStudio-Setup.exe'
Remove-Item $out -ErrorAction SilentlyContinue
& $makensis /INPUTCHARSET UTF8 /V3 /WX "/DVERSION=$Version" "/DSTAGE=$Stage" "/DOUTFILE=$out" "$Here\genstudio.nsi" | Tee-Object -FilePath "$Build\makensis.log" | Out-Null
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $out)) { Get-Content "$Build\makensis.log" -Tail 40; throw 'makensis завершился с ошибкой' }

$zip = Join-Path $Dist 'GenStudio-Setup.zip'
Remove-Item $zip -ErrorAction SilentlyContinue
Compress-Archive -Path $out -DestinationPath $zip -CompressionLevel Optimal
Get-ChildItem $Dist | Format-Table Name, Length | Out-Host
