<#
  E2E-проверка установщика на GitHub Actions (windows-latest, без GPU). PowerShell 7.

  1. Тихая установка: GenStudio-Setup.exe /S /ENGINE=cpu /D=<InstallDir>
     (/ENGINE=cpu — скачивается обычная NVIDIA-сборка портативки, в engine.json пишется flavor=cpu и --cpu).
  2. Проверка раскладки, engine.json, genstudio.pth, реестра, ярлыков, PE-заголовка и иконки GenStudio.exe.
  3. Пустые (фиктивные) файлы всех моделей каталога во временной папке моделей + extra_model_paths.yaml.
  4. Запуск движка: python_embeded\python.exe -s ComfyUI\main.py --cpu ...; ожидание /system_stats.
  5. Запуск API приложения без окна: python -s -m genstudio --headless --no-engine --comfy-url ... --port 8199.
  6. POST /api/validate {model_id, mode_id[, variant_id]} для каждой модели/режима каталога
     (валидация промпта в ComfyUI без сэмплинга).
  7. Тихое удаление и проверка, что всё убрано (модели по умолчанию остаются).
#>
param(
    [Parameter(Mandatory)] [string]$Setup,
    [string]$InstallDir = 'D:\GenStudioCI',
    [string]$LogDir = "$env:TEMP\gs-logs",
    [int]$ApiPort = 8199,
    [int]$ComfyPort = 8188
)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$failures = [System.Collections.Generic.List[string]]::new()
function Step($m) { Write-Host "`n=== $m" -ForegroundColor Cyan }
function Check([bool]$cond, [string]$what) {
    if ($cond) { Write-Host "  OK   $what" -ForegroundColor Green }
    else { Write-Host "  FAIL $what" -ForegroundColor Red; $failures.Add($what) }
}
$appData = Join-Path $env:APPDATA 'GenStudio'
$engine = Join-Path $InstallDir 'engine'
$py = Join-Path $engine 'python_embeded\python.exe'
$procs = @()

try {
    # ------------------------------------------------------------ 1. установка
    Step 'Тихая установка'
    $setupPath = (Resolve-Path $Setup).Path
    $t = [Diagnostics.Stopwatch]::StartNew()
    # /D= должен быть последним и без кавычек
    $p = Start-Process -FilePath $setupPath -ArgumentList @('/S', '/ENGINE=cpu', "/D=$InstallDir") -PassThru -Wait
    Write-Host ("  установщик: код {0}, {1:N0} с" -f $p.ExitCode, $t.Elapsed.TotalSeconds)
    Check ($p.ExitCode -eq 0) 'установщик завершился с кодом 0'
    Copy-Item (Join-Path $appData 'engine_setup.log') $LogDir -ErrorAction SilentlyContinue

    # ------------------------------------------------------------ 2. раскладка
    Step 'Раскладка установки'
    foreach ($rel in @('GenStudio.exe', 'GenStudio.ico', 'Uninstall.exe', 'tools\engine_setup.ps1', 'tools\7za.exe',
                       'app\genstudio\__init__.py', 'app\genstudio\__main__.py',
                       'engine\python_embeded\python.exe', 'engine\python_embeded\pythonw.exe', 'engine\ComfyUI\main.py',
                       'engine\python_embeded\Lib\site-packages\genstudio.pth')) {
        Check (Test-Path -LiteralPath (Join-Path $InstallDir $rel)) "есть $rel"
    }
    Check (-not (Test-Path (Join-Path $InstallDir '_download\*.7z'))) 'архив движка удалён после распаковки'
    Check (-not (Test-Path (Join-Path $InstallDir '_extract'))) 'временная папка распаковки удалена'

    $ej = Join-Path $appData 'engine.json'
    Check (Test-Path $ej) 'есть %APPDATA%\GenStudio\engine.json'
    if (Test-Path $ej) {
        $e = Get-Content $ej -Raw | ConvertFrom-Json
        Copy-Item $ej $LogDir
        Check ($e.flavor -eq 'cpu') "engine.json flavor = cpu (сейчас: $($e.flavor))"
        Check (@($e.extra_args) -contains '--cpu') 'engine.json extra_args содержит --cpu'
        Check ([bool]$e.comfyui_version) "версия ComfyUI записана ($($e.comfyui_version))"
    }
    $piplist = & $py -s -m pip list --format=freeze 2>$null
    Check ([bool]($piplist | Select-String -Pattern '^pywebview==')) 'pywebview установлен во встроенный Python'
    Check ([bool]($piplist | Select-String -Pattern '^psutil==')) 'psutil установлен во встроенный Python'
    $imp = & $py -s -c "import genstudio, os; print(os.path.dirname(genstudio.__file__))" 2>&1
    Check ($LASTEXITCODE -eq 0 -and "$imp" -like "*app\genstudio*") "genstudio импортируется через genstudio.pth ($imp)"

    $uk = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\GenStudio'
    Check (Test-Path $uk) 'запись в «Программы и компоненты»'
    if (Test-Path $uk) {
        $u = Get-ItemProperty $uk
        Check ($u.DisplayName -eq 'GenStudio' -and $u.Publisher -and $u.DisplayVersion -and $u.DisplayIcon -and $u.EstimatedSize -gt 0) 'DisplayName/Publisher/Version/Icon/EstimatedSize заполнены'
    }
    $desk = [Environment]::GetFolderPath('Desktop')
    $prog = [Environment]::GetFolderPath('Programs')
    Check (Test-Path (Join-Path $desk 'GenStudio.lnk')) 'ярлык на рабочем столе'
    Check (Test-Path (Join-Path $prog 'GenStudio.lnk')) 'ярлык в меню «Пуск»'

    # PE: GUI-подсистема x64 и иконка в ресурсах
    $exe = Join-Path $InstallDir 'GenStudio.exe'
    $b = [IO.File]::ReadAllBytes($exe)
    $pe = [BitConverter]::ToInt32($b, 0x3c)
    $machine = [BitConverter]::ToUInt16($b, $pe + 4)
    $subsys = [BitConverter]::ToUInt16($b, $pe + 24 + 68)
    Check ($machine -eq 0x8664) 'GenStudio.exe — x64'
    Check ($subsys -eq 2) 'GenStudio.exe — GUI (без консоли)'
    Add-Type -Namespace GS -Name Res -MemberDefinition @'
[DllImport("kernel32.dll", SetLastError=true, CharSet=CharSet.Unicode)] public static extern IntPtr LoadLibraryExW(string f, IntPtr h, uint flags);
[DllImport("kernel32.dll", SetLastError=true)] public static extern IntPtr FindResourceW(IntPtr h, IntPtr name, IntPtr type);
[DllImport("kernel32.dll")] public static extern bool FreeLibrary(IntPtr h);
'@
    $h = [GS.Res]::LoadLibraryExW($exe, [IntPtr]::Zero, 0x2)  # LOAD_LIBRARY_AS_DATAFILE
    $icoRes = [GS.Res]::FindResourceW($h, [IntPtr]1, [IntPtr]14)  # RT_GROUP_ICON
    Check ($h -ne [IntPtr]::Zero -and $icoRes -ne [IntPtr]::Zero) 'у GenStudio.exe есть иконка (RT_GROUP_ICON)'
    if ($h -ne [IntPtr]::Zero) { [void][GS.Res]::FreeLibrary($h) }

    # ------------------------------------------------------------ 3. фиктивные модели
    Step 'Фиктивные файлы моделей'
    $models = 'D:\gs_models_ci'
    $out = 'D:\gs_out_ci'
    New-Item -ItemType Directory -Force -Path $models, $out | Out-Null
    $catalog = Get-Content (Join-Path $InstallDir 'app\genstudio\catalog.json') -Raw -Encoding utf8 | ConvertFrom-Json
    $dirs = [System.Collections.Generic.HashSet[string]]::new()
    foreach ($d in @('diffusion_models', 'text_encoders', 'vae', 'checkpoints', 'loras', 'clip_vision', 'latent_upscale_models', 'model_patches')) { [void]$dirs.Add($d) }
    $nfiles = 0
    foreach ($f in $catalog.files.PSObject.Properties) {
        $dir = Join-Path $models $f.Value.dir
        [void]$dirs.Add($f.Value.dir)
        $target = Join-Path $dir $f.Value.filename
        New-Item -ItemType Directory -Force -Path (Split-Path $target) | Out-Null
        [IO.File]::WriteAllBytes($target, [byte[]]::new(1024))
        $nfiles++
    }
    Write-Host "  создано файлов: $nfiles"
    $yaml = Join-Path $LogDir 'extra_model_paths.ci.yaml'
    $lines = @('genstudio_ci:', "    base_path: $models")
    foreach ($d in $dirs) { $lines += "    ${d}: $d" }
    # как в приложении (modelpaths.build_yaml): исправления ComfyUI от GenStudio
    $fixesDir = Join-Path $InstallDir 'app\genstudio\comfy_nodes'
    Check (Test-Path (Join-Path $fixesDir 'genstudio_fixes\__init__.py')) 'в установке есть genstudio_fixes'
    $lines += 'genstudio_fixes:'
    $lines += "    custom_nodes: $fixesDir"
    $lines | Set-Content -Encoding utf8 $yaml

    # конфиг приложения: папка моделей/вывода
    New-Item -ItemType Directory -Force -Path $appData | Out-Null
    $cfgPath = Join-Path $appData 'config.json'
    $cfg = @{}
    if (Test-Path $cfgPath) { $cfg = Get-Content $cfgPath -Raw | ConvertFrom-Json -AsHashtable }
    $cfg['models_dir'] = $models
    $cfg['output_dir'] = $out
    $cfg | ConvertTo-Json -Depth 8 | Set-Content -Encoding utf8NoBOM $cfgPath

    # ------------------------------------------------------------ 4. движок
    Step 'Запуск движка ComfyUI (--cpu)'
    $engArgs = "-s ComfyUI\main.py --cpu --listen 127.0.0.1 --port $ComfyPort --disable-auto-launch --extra-model-paths-config `"$yaml`" --output-directory `"$out`""
    $procs += Start-Process -FilePath $py -ArgumentList $engArgs -WorkingDirectory $engine -PassThru -NoNewWindow `
        -RedirectStandardOutput (Join-Path $LogDir 'comfy.out.log') -RedirectStandardError (Join-Path $LogDir 'comfy.err.log')
    $ready = $false
    for ($i = 0; $i -lt 120 -and -not $ready; $i++) {
        Start-Sleep -Seconds 5
        try { $null = Invoke-RestMethod "http://127.0.0.1:$ComfyPort/system_stats" -TimeoutSec 5; $ready = $true } catch { }
        if ($procs[0].HasExited) { break }
    }
    Check $ready 'ComfyUI отвечает на /system_stats'
    if (-not $ready) {
        foreach ($lf in @((Join-Path $LogDir 'comfy.err.log'), (Join-Path $LogDir 'comfy.out.log'))) {
            if (Test-Path $lf) { Write-Host "----- $lf"; Get-Content $lf -Tail 60 | ForEach-Object { Write-Host "  | $_" } }
        }
    }

    # ------------------------------------------------------------ 5. API приложения
    Step 'Запуск API GenStudio (--headless)'
    $env:GENSTUDIO_CI = '1'
    $procs += Start-Process -FilePath $py -ArgumentList "-s -X utf8 -m genstudio --headless --no-engine --comfy-url http://127.0.0.1:$ComfyPort --port $ApiPort" `
        -WorkingDirectory (Join-Path $InstallDir 'app') -PassThru -NoNewWindow `
        -RedirectStandardOutput (Join-Path $LogDir 'app.out.log') -RedirectStandardError (Join-Path $LogDir 'app.err.log')
    $apiReady = $false
    for ($i = 0; $i -lt 60 -and -not $apiReady; $i++) {
        Start-Sleep -Seconds 2
        try { $null = Invoke-WebRequest "http://127.0.0.1:$ApiPort/" -TimeoutSec 5; $apiReady = $true } catch { }
        if ($procs[1].HasExited) { break }
    }
    Check $apiReady 'API GenStudio отвечает'

    # ------------------------------------------------------------ 6. валидация всех моделей/режимов
    if ($ready -and $apiReady) {
        Step 'POST /api/validate для каждой модели и режима'
        $results = @()
        foreach ($m in $catalog.models) {
            $variants = @($null)
            if ($m.PSObject.Properties.Name -contains 'variants' -and @($m.variants).Count -gt 0) { $variants = @($m.variants | ForEach-Object { $_.id }) }
            foreach ($mode in @($m.modes)) {
                foreach ($v in $variants) {
                    $body = @{ model_id = $m.id; mode_id = $mode }
                    if ($v) { $body['variant_id'] = $v }
                    $ok = $false; $detail = ''
                    try {
                        $r = Invoke-WebRequest "http://127.0.0.1:$ApiPort/api/validate" -Method Post -ContentType 'application/json' `
                            -Body ($body | ConvertTo-Json -Compress) -TimeoutSec 120 -SkipHttpErrorCheck
                        $detail = $r.Content
                        $ok = ($r.StatusCode -eq 200)
                        try { $j = $r.Content | ConvertFrom-Json; if ($j.PSObject.Properties.Name -contains 'ok') { $ok = $ok -and [bool]$j.ok } } catch { }
                    } catch { $detail = $_.Exception.Message }
                    $label = "$($m.id)/$mode" + $(if ($v) { "/$v" } else { '' })
                    Check $ok "validate $label"
                    if (-not $ok) { Write-Host "       $detail" }
                    $results += [pscustomobject]@{ model = $m.id; mode = $mode; variant = $v; ok = $ok; response = $detail }
                }
            }
        }
        $results | ConvertTo-Json -Depth 6 | Set-Content -Encoding utf8 (Join-Path $LogDir 'validate-results.json')
        Check ($results.Count -gt 0) "проверено сочетаний модель/режим: $($results.Count)"

        # все сочетания, включая «Пример / референс»: поза / глубина / контуры / как есть, видео или фото, размер
        try {
            $va = Invoke-RestMethod "http://127.0.0.1:$ApiPort/api/validate_all" -TimeoutSec 1800
            $va.data | ConvertTo-Json -Depth 8 | Set-Content -Encoding utf8 (Join-Path $LogDir 'validate-all.json')
            $failed = @($va.data.summary.failed)
            Check ($failed.Count -eq 0) "validate_all: $($va.data.summary.ok)/$($va.data.summary.total) без ошибок"
            foreach ($f in $failed) { Write-Host "       FAIL $f" }
        } catch { Check $false "validate_all: $($_.Exception.Message)" }

        # исправления ComfyUI от GenStudio подключены (сохранение SDXL-чекпойнта при вшивании LoRA)
        $etxt = ''
        foreach ($lf in @((Join-Path $LogDir 'comfy.out.log'), (Join-Path $LogDir 'comfy.err.log'))) {
            if (Test-Path $lf) { $etxt += (Get-Content $lf -Raw -Encoding utf8) }
        }
        Check ($etxt -match 'genstudio_fixes: ') 'движок загрузил genstudio_fixes'
    }

    # ------------------------------------------------------------ 6a. офлайн-переводчик RU→EN (реальная загрузка модели)
    if ($apiReady) {
        Step 'Перевод промпта RU→EN (Opus-MT, первая загрузка ≈300 МБ)'
        $src = 'Девушка в красном пальто идёт по ночной улице под дождём, вывеска «Алматы» светится неоном. Камера медленно отъезжает назад.'
        $tr = $null
        try {
            $r = Invoke-RestMethod "http://127.0.0.1:$ApiPort/api/translate" -Method Post -ContentType 'application/json; charset=utf-8' `
                -Body ([System.Text.Encoding]::UTF8.GetBytes((@{ text = $src } | ConvertTo-Json -Compress))) -TimeoutSec 900
            $tr = $r.data.text
        } catch { Write-Host "       $($_.Exception.Message)" }
        Write-Host "       RU: $src"
        Write-Host "       EN: $tr"
        Check ([bool]$tr) 'переводчик вернул текст'
        if (-not $tr) {
            foreach ($lf in @((Join-Path $appData 'logs\translator.log'), (Join-Path $LogDir 'app.err.log'), (Join-Path $appData 'logs\genstudio.log'))) {
                if (Test-Path $lf) { Write-Host "       --- $lf (хвост)"; Get-Content $lf -Tail 40 | ForEach-Object { Write-Host "       $_" } }
            }
        }
        if ($tr) {
            Check ($tr.Contains('«Алматы»')) 'текст в кавычках «…» не переведён'
            $outside = $tr.Replace('«Алматы»', '')
            Check (-not ($outside -match '[А-Яа-яЁё]')) 'вне кавычек не осталось кириллицы'
            Check ($tr -match '(?i)rain|coat|street') 'перевод осмысленный (rain/coat/street)'
            Check (-not ($tr -match 'ZQX')) 'служебные заглушки не попали в текст'
        }
        $t0 = Get-Date
        try { $r2 = Invoke-RestMethod "http://127.0.0.1:$ApiPort/api/translate" -Method Post -ContentType 'application/json; charset=utf-8' `
                -Body ([System.Text.Encoding]::UTF8.GetBytes((@{ text = 'Кот сидит на крыше на закате' } | ConvertTo-Json -Compress))) -TimeoutSec 120 } catch { }
        $sec = ((Get-Date) - $t0).TotalSeconds
        Write-Host ("       повторный перевод: {0:N1} с → {1}" -f $sec, $r2.data.text)
        Check ($sec -lt 20) 'повторный перевод быстрый (модель уже загружена)'

        Step 'Перевод EN→RU (opus-mt-en-ru, ≈300 МБ) и обратно без порчи'
        $en = 'A woman in a red coat walks down a rainy street at night, 35mm, (masterpiece:1.2). Neon signs glow behind her.'
        $ru = $null; $back = $null
        try {
            $ru = Invoke-RestMethod "http://127.0.0.1:$ApiPort/api/translate" -Method Post -ContentType 'application/json; charset=utf-8' `
                -Body ([System.Text.Encoding]::UTF8.GetBytes((@{ text = $en; direction = 'en-ru' } | ConvertTo-Json -Compress))) -TimeoutSec 900
            $back = Invoke-RestMethod "http://127.0.0.1:$ApiPort/api/translate" -Method Post -ContentType 'application/json; charset=utf-8' `
                -Body ([System.Text.Encoding]::UTF8.GetBytes((@{ text = $ru.data.text; direction = 'ru-en'; pairs = $ru.data.pairs } | ConvertTo-Json -Compress -Depth 6))) -TimeoutSec 300
        } catch { Write-Host "       $($_.Exception.Message)" }
        Write-Host "       EN→RU: $($ru.data.text)"
        Write-Host "       RU→EN: $($back.data.text)"
        Check ($ru -and ($ru.data.text -match '[А-Яа-я]')) 'перевод на русский'
        Check ($ru -and $ru.data.text.Contains('35mm') -and $ru.data.text.Contains('(masterpiece:1.2)')) '35mm и (masterpiece:1.2) не тронуты'
        Check ($back -and $back.data.text -eq $en) 'туда-обратно без правок — исходный английский дословно'
    }

    # ------------------------------------------------------------ 6a1. голосовой ввод (Whisper small на CPU, реальная загрузка)
    if ($apiReady) {
        Step 'Голосовой ввод: WAV → /api/voice/transcribe (Whisper small, первая загрузка ≈1 ГБ)'
        $wav = Join-Path $LogDir 'voice_test.wav'
        $spoken = $false
        try {
            # речь из встроенного синтезатора Windows (SAPI): 16 кГц, 16 бит, моно
            $fs = New-Object -ComObject SAPI.SpFileStream
            $fmt = New-Object -ComObject SAPI.SpAudioFormat
            $fmt.Type = 18  # SAFT16kHz16BitMono
            $fs.Format = $fmt
            $fs.Open($wav, 3, $false)
            $v = New-Object -ComObject SAPI.SpVoice
            $v.AudioOutputStream = $fs
            $null = $v.Speak('A red fox is running through the snow at sunset.')
            $fs.Close()
            $spoken = (Test-Path $wav) -and ((Get-Item $wav).Length -gt 20000)
        } catch { Write-Host "       SAPI недоступен: $($_.Exception.Message)" }
        if (-not $spoken) {
            # запасной вариант — 2 с тона 440 Гц: проверяем только, что цепочка не падает
            $sr = 16000; $n = $sr * 2
            $ms = New-Object System.IO.MemoryStream; $bw = New-Object System.IO.BinaryWriter($ms)
            $bw.Write([Text.Encoding]::ASCII.GetBytes('RIFF')); $bw.Write([int](36 + $n * 2)); $bw.Write([Text.Encoding]::ASCII.GetBytes('WAVEfmt '))
            $bw.Write([int]16); $bw.Write([int16]1); $bw.Write([int16]1); $bw.Write([int]$sr); $bw.Write([int]($sr * 2)); $bw.Write([int16]2); $bw.Write([int16]16)
            $bw.Write([Text.Encoding]::ASCII.GetBytes('data')); $bw.Write([int]($n * 2))
            for ($i = 0; $i -lt $n; $i++) { $bw.Write([int16](8000 * [Math]::Sin(2 * [Math]::PI * 440 * $i / $sr))) }
            $bw.Flush(); [IO.File]::WriteAllBytes($wav, $ms.ToArray())
        }
        try { $null = Invoke-RestMethod "http://127.0.0.1:$ApiPort/api/voice/settings" -Method Post -ContentType 'application/json' `
                -Body '{"model":"small","language":"auto"}' -TimeoutSec 30 } catch { }
        $vs = $null
        try { $vs = Invoke-RestMethod "http://127.0.0.1:$ApiPort/api/voice/status" -TimeoutSec 30 } catch { }
        Check ($vs -and $vs.ok) 'GET /api/voice/status отвечает'
        $vr = $null; $t0 = Get-Date
        try { $vr = Invoke-RestMethod "http://127.0.0.1:$ApiPort/api/voice/transcribe?lang=auto" -Method Post -ContentType 'audio/wav' `
                -InFile $wav -TimeoutSec 1500 } catch { Write-Host "       $($_.Exception.Message)" }
        Write-Host ("       распознано за {0:N0} с (с загрузкой): «{1}» [{2}]" -f ((Get-Date) - $t0).TotalSeconds, $vr.data.text, $vr.data.language)
        Check ($vr -and $vr.ok) 'voice_worker запустился и вернул ответ'
        if ($spoken -and $vr -and $vr.ok) { Check ($vr.data.text -match '(?i)fox|snow') 'речь распознана (fox/snow)' }
        if (-not ($vr -and $vr.ok)) {
            foreach ($lf in @((Join-Path $appData 'logs\voice.log'), (Join-Path $LogDir 'app.err.log'))) {
                if (Test-Path $lf) { Write-Host "       --- $lf (хвост)"; Get-Content $lf -Tail 40 | ForEach-Object { Write-Host "       $_" } }
            }
        }
        try { $null = Invoke-RestMethod "http://127.0.0.1:$ApiPort/api/voice/unload" -Method Post -ContentType 'application/json' -Body '{}' -TimeoutSec 30 } catch { }
    }

    # ------------------------------------------------------------ 6a2. поиск LoRA на Civitai (живой API)
    if ($apiReady) {
        Step 'Поиск LoRA на Civitai для Wan 2.2 5B и SDXL'
        foreach ($mid in @('wan22_ti2v_5b', 'sdxl', 'flux2_klein_4b')) {
            $cv = $null
            try { $cv = Invoke-RestMethod "http://127.0.0.1:$ApiPort/api/civitai/search?model_id=$mid&sort=popular" -TimeoutSec 90 } catch { Write-Host "       $mid : $($_.Exception.Message)" }
            if ($cv -and $cv.ok) {
                $n = @($cv.data.items).Count
                Write-Host ("       {0}: базовые модели Civitai = [{1}], найдено LoRA: {2}{3}" -f $mid, ($cv.data.bases -join ', '), $n, $(if ($n) { ', первая: ' + $cv.data.items[0].name } else { '' }))
                if ($mid -ne 'flux2_klein_4b') { Check ($n -gt 0) "Civitai отдаёт LoRA для $mid" }
            } else { Check $false "поиск Civitai для $mid" }
        }
    }

    # ------------------------------------------------------------ 6b. окно приложения (GUI) не зависает
    Step 'Запуск окна GenStudio (мастер настройки) и проверка, что оно отвечает'
    if (-not $procs[1].HasExited) { Stop-Process -Id $procs[1].Id -Force -ErrorAction SilentlyContinue; Start-Sleep -Seconds 2 }
    $appLog = Join-Path $appData 'logs\genstudio.log'
    $logStart = if (Test-Path $appLog) { (Get-Item $appLog).Length } else { 0 }
    $gui = Start-Process -FilePath (Join-Path $InstallDir 'GenStudio.exe') `
        -ArgumentList "--setup --no-engine --comfy-url http://127.0.0.1:$ComfyPort --port $ApiPort" -PassThru
    $win = $null
    for ($i = 0; $i -lt 60 -and -not $win; $i++) {
        Start-Sleep -Seconds 2
        $win = Get-Process pythonw -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 -and $_.MainWindowTitle -like 'GenStudio*' } | Select-Object -First 1
    }
    Check ($null -ne $win) 'окно GenStudio появилось'
    if ($win) {
        $hung = 0
        for ($i = 0; $i -lt 10; $i++) {
            Start-Sleep -Seconds 3
            $p = Get-Process -Id $win.Id -ErrorAction SilentlyContinue
            if (-not $p) { break }
            $p.Refresh()
            if (-not $p.Responding -or $p.MainWindowTitle -like '*Не отвечает*' -or $p.MainWindowTitle -like '*Not Responding*') { $hung++ }
        }
        Check ($hung -eq 0) "окно отвечает 30 секунд подряд (зависаний: $hung)"
        $setupOk = $false
        try { $si = Invoke-RestMethod "http://127.0.0.1:$ApiPort/api/setup/info" -TimeoutSec 30; $setupOk = $true } catch { }
        Check $setupOk 'мастер получает данные о компьютере (/api/setup/info)'
        try {
            Add-Type -AssemblyName System.Windows.Forms, System.Drawing
            $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
            $bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
            $g = [System.Drawing.Graphics]::FromImage($bmp); $g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size)
            $bmp.Save((Join-Path $LogDir 'gui-setup.png')); $g.Dispose(); $bmp.Dispose()
        } catch { Write-Host "  (скриншот не снят: $($_.Exception.Message))" }
        $newLog = ''
        if (Test-Path $appLog) {
            $fs = [System.IO.File]::Open($appLog, 'Open', 'Read', 'ReadWrite'); $fs.Seek($logStart, 'Begin') | Out-Null
            $newLog = (New-Object System.IO.StreamReader($fs)).ReadToEnd(); $fs.Close()
        }
        Check (-not ($newLog -match 'Error while processing window|maximum recursion')) 'нет ошибок обхода js_api pywebview в логе'
        Get-Process pythonw -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$InstallDir*" } | Stop-Process -Force -ErrorAction SilentlyContinue
    }
}
finally {
    Copy-Item (Join-Path $appData '*.log') $LogDir -ErrorAction SilentlyContinue
    Copy-Item (Join-Path $appData 'logs') (Join-Path $LogDir 'app-logs') -Recurse -ErrorAction SilentlyContinue
}

# ------------------------------------------------------------ 7. удаление
Step 'Тихое удаление (движок и API оставлены запущенными — их должен закрыть деинсталлятор)'
$un = Join-Path $InstallDir 'Uninstall.exe'
if (Test-Path $un) {
    # деинсталлятор копирует себя во временную папку и сразу возвращает управление — ждём, пока исчезнет папка
    Start-Process -FilePath $un -ArgumentList '/S' -Wait
    for ($i = 0; $i -lt 180 -and (Test-Path (Join-Path $InstallDir 'Uninstall.exe')); $i++) { Start-Sleep -Seconds 5 }
    Start-Sleep -Seconds 5
    Check (-not (Test-Path $InstallDir)) 'папка установки удалена'
    if (Test-Path $InstallDir) { Get-ChildItem $InstallDir -Recurse -Depth 2 | Select-Object -First 30 FullName | Out-Host }
    Check (-not (Test-Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\GenStudio')) 'запись в «Программы и компоненты» удалена'
    Check (-not (Test-Path (Join-Path ([Environment]::GetFolderPath('Desktop')) 'GenStudio.lnk'))) 'ярлык на рабочем столе удалён'
    Check (-not (Test-Path (Join-Path ([Environment]::GetFolderPath('Programs')) 'GenStudio.lnk'))) 'ярлык в «Пуске» удалён'
    Check (-not (Test-Path (Join-Path $appData 'engine.json'))) 'engine.json удалён'
    Check (Test-Path 'D:\gs_models_ci\diffusion_models') 'модели по умолчанию сохранены'
    $left = @(Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($InstallDir, 'OrdinalIgnoreCase') })
    Check ($left.Count -eq 0) 'процессы GenStudio/движка закрыты'
} else {
    Check $false 'Uninstall.exe найден'
}
foreach ($pr in $procs) { try { if (-not $pr.HasExited) { $pr.Kill() } } catch { } }

Write-Host ''
if ($failures.Count -gt 0) {
    Write-Host "ПРОВАЛЕНО проверок: $($failures.Count)" -ForegroundColor Red
    $failures | ForEach-Object { Write-Host "  - $_" }
    exit 1
}
Write-Host 'Все проверки пройдены.' -ForegroundColor Green
exit 0
