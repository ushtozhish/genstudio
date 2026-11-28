<#
  GenStudio — установка / переустановка движка (ComfyUI portable) под видеокарту этого ПК.

  Используется:
    * установщиком GenStudio-Setup.exe (через nsExec, вывод построчно в окно «Детали»);
    * приложением GenStudio (Настройки → «Переустановить движок под эту видеокарту»):
        powershell.exe -NoProfile -ExecutionPolicy Bypass -File "<install>\tools\engine_setup.ps1" `
            -Action Install -InstallDir "<install>" -Flavor auto -Gui -WaitPid <pid приложения> -Relaunch
      Приложение должно завершиться само (движок нельзя заменить, пока работает его python).

  Действия (-Action):
    Detect    — определить ОС/видеокарты/драйвер/WebView2 и подходящий вариант движка.
                -OutFile <путь>.json → JSON (UTF-8 без BOM); иначе key=value (UTF-16 LE) для установщика.
    Install   — скачать (с докачкой) + распаковать + pip install pywebview psutil + engine.json.
                -Source download|external|keep, -ExternalDir для external.
    WebView2  — проверить и при отсутствии установить Microsoft Edge WebView2 Runtime.
    VCRedist  — проверить и при отсутствии установить Microsoft Visual C++ Redistributable x64
                (нужен PyTorch: без msvcp140.dll движок падает с ошибкой c10.dll).
    Stop      — закрыть процессы, запущенные из папки -InstallDir (для деинсталлятора/обновления).
    Paths     — прочитать папку моделей из %APPDATA%\GenStudio\config.json (models_dir) → -OutFile (UTF-16).

  Варианты движка (-Flavor): auto | nvidia | nvidia_cu126 | amd | intel | cpu
  Результат: %APPDATA%\GenStudio\engine.json
  Лог:       %APPDATA%\GenStudio\engine_setup.log
  Коды выхода: 0 — успех, 1 — ошибка, 2 — отменено пользователем.

  Совместимость: Windows PowerShell 5.1 (встроен в Windows 10/11). Файл сохранён в UTF-8 с BOM.
#>
[CmdletBinding()]
param(
    [ValidateSet('Detect', 'Install', 'WebView2', 'VCRedist', 'Stop', 'Paths')]
    [string]$Action = 'Detect',
    [string]$InstallDir = '',
    [ValidateSet('auto', 'nvidia', 'nvidia_cu126', 'amd', 'intel', 'cpu')]
    [string]$Flavor = 'auto',
    [ValidateSet('download', 'external', 'keep')]
    [string]$Source = 'download',
    [string]$ExternalDir = '',
    [string]$OutFile = '',
    [string]$BaseUrl = 'https://github.com/Comfy-Org/ComfyUI/releases/latest/download',
    [switch]$Gui,
    [int]$WaitPid = 0,
    [switch]$Relaunch,
    [switch]$Ansi,
    [switch]$KeepArchive,
    [long]$ProgressHwnd = 0
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0

# ---------------------------------------------------------------- вывод / лог
if ($Ansi) {
    # nsExec (установщик NSIS) читает вывод в ANSI-кодировке системы
    try { [Console]::OutputEncoding = [Text.Encoding]::Default } catch { }
} else {
    try { [Console]::OutputEncoding = New-Object Text.UTF8Encoding($false) } catch { }
}

$script:AppData = Join-Path ([Environment]::GetFolderPath('ApplicationData')) 'GenStudio'
if (-not (Test-Path -LiteralPath $script:AppData)) { New-Item -ItemType Directory -Path $script:AppData -Force | Out-Null }
$script:LogPath = Join-Path $script:AppData 'engine_setup.log'
$script:Cancel = $false
$script:Form = $null
$script:Label = $null
$script:Bar = $null

function Write-Log([string]$text) {
    $line = '{0}  {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $text
    try { [IO.File]::AppendAllText($script:LogPath, $line + "`r`n", (New-Object Text.UTF8Encoding($false))) } catch { }
}

function Say([string]$text) {
    Write-Log $text
    try { [Console]::Out.WriteLine($text); [Console]::Out.Flush() } catch { }
    if ($script:Label) { $script:Label.Text = $text; Pump }
}

# Строка состояния над полосой прогресса установщика: обновляется на месте, без новых строк в «Деталях».
function Status([string]$text) {
    if ($script:NsisStatus -ne [IntPtr]::Zero) {
        try { [void][GenStudio.Win32]::SetWindowTextW($script:NsisStatus, $text) } catch { }
    } elseif ($script:Label) { $script:Label.Text = $text; Pump }
    else { try { [Console]::Out.WriteLine($text); [Console]::Out.Flush() } catch { } }
}

function Pump {
    if ($script:Form) {
        [System.Windows.Forms.Application]::DoEvents()
        if ($script:Cancel) { throw (New-Object OperationCanceledException('Отменено пользователем')) }
    }
}

function Set-Progress([int]$pct) {
    if ($script:NsisBar -ne [IntPtr]::Zero -and $pct -ge 0) {
        # полоса прогресса установщика NSIS (диапазон 0..30000)
        try { [void][GenStudio.Win32]::SendMessage($script:NsisBar, 0x402, [IntPtr]([Math]::Min(100, $pct) * 300), [IntPtr]::Zero) } catch { }
    }
    if ($script:Bar) {
        if ($pct -lt 0) { $script:Bar.Style = 'Marquee' }
        else { $script:Bar.Style = 'Continuous'; $script:Bar.Value = [Math]::Max(0, [Math]::Min(100, $pct)) }
        Pump
    }
}

function Show-Gui {
    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing
    [System.Windows.Forms.Application]::EnableVisualStyles()
    $f = New-Object System.Windows.Forms.Form
    $f.Text = 'GenStudio — установка движка'
    $f.Width = 620; $f.Height = 210
    $f.FormBorderStyle = 'FixedDialog'; $f.MaximizeBox = $false; $f.MinimizeBox = $true
    $f.StartPosition = 'CenterScreen'; $f.TopMost = $true
    $f.Font = New-Object System.Drawing.Font('Segoe UI', 10)
    $ico = Join-Path $InstallDir 'GenStudio.ico'
    if ($InstallDir -and (Test-Path -LiteralPath $ico)) { try { $f.Icon = New-Object System.Drawing.Icon($ico) } catch { } }
    $l = New-Object System.Windows.Forms.Label
    $l.Left = 16; $l.Top = 14; $l.Width = 572; $l.Height = 64; $l.Text = 'Подготовка…'
    $b = New-Object System.Windows.Forms.ProgressBar
    $b.Left = 16; $b.Top = 84; $b.Width = 572; $b.Height = 22; $b.Minimum = 0; $b.Maximum = 100
    $c = New-Object System.Windows.Forms.Button
    $c.Text = 'Отмена'; $c.AutoSize = $true; $c.AutoSizeMode = 'GrowAndShrink'; $c.Left = 500; $c.Top = 118
    $c.Add_Click({ $script:Cancel = $true })
    $f.Add_FormClosing({ param($s, $e) if (-not $script:Done) { $script:Cancel = $true; $e.Cancel = $true } })
    $f.Controls.AddRange(@($l, $b, $c))
    $f.Show()
    $script:Form = $f; $script:Label = $l; $script:Bar = $b
    Pump
}

function Close-Gui([string]$final, [bool]$ok) {
    if ($script:Form) {
        $script:Done = $true
        $icon = 'Information'
        if (-not $ok) { $icon = 'Error' }
        [void][System.Windows.Forms.MessageBox]::Show($script:Form, $final, 'GenStudio', 'OK', $icon)
        $script:Form.Close()
        $script:Form = $null; $script:Label = $null; $script:Bar = $null
    }
}
$script:Done = $false
$script:NsisBar = [IntPtr]::Zero
$script:NsisStatus = [IntPtr]::Zero
if ($ProgressHwnd -ne 0) {
    try {
        Add-Type -Namespace GenStudio -Name Win32 -MemberDefinition @'
[DllImport("user32.dll")] public static extern IntPtr SendMessage(IntPtr hWnd, int msg, IntPtr wParam, IntPtr lParam);
[DllImport("user32.dll")] public static extern bool IsWindow(IntPtr hWnd);
[DllImport("user32.dll")] public static extern IntPtr GetParent(IntPtr hWnd);
[DllImport("user32.dll")] public static extern IntPtr GetDlgItem(IntPtr hDlg, int id);
[DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern bool SetWindowTextW(IntPtr hWnd, string text);
'@
        $h = [IntPtr]$ProgressHwnd
        if ([GenStudio.Win32]::IsWindow($h)) {
            $script:NsisBar = $h
            [void][GenStudio.Win32]::SendMessage($h, 0x406, [IntPtr]::Zero, [IntPtr]30000)  # PBM_SETRANGE32
            # надпись над полосой (элемент 1006 того же диалога)
            $dlg = [GenStudio.Win32]::GetParent($h)
            if ($dlg -ne [IntPtr]::Zero) { $script:NsisStatus = [GenStudio.Win32]::GetDlgItem($dlg, 1006) }
        }
    } catch { $script:NsisBar = [IntPtr]::Zero }
}

$script:RuCulture = [Globalization.CultureInfo]::GetCultureInfo('ru-RU')
function Format-MB([double]$bytes) { return (($bytes / 1MB).ToString('N0', $script:RuCulture) + ' МБ') }
function Format-Time([double]$sec) {
    if ($sec -lt 0 -or [double]::IsInfinity($sec) -or [double]::IsNaN($sec)) { return '—' }
    $s = [int][Math]::Round($sec)
    if ($s -ge 3600) { return ('{0} ч {1} мин' -f [int][Math]::Floor($s / 3600), [int][Math]::Floor(($s % 3600) / 60)) }
    if ($s -ge 60) { return ('{0} мин {1} с' -f [int][Math]::Floor($s / 60), ($s % 60)) }
    return ('{0} с' -f $s)
}

function Write-JsonFile([string]$path, $obj) {
    $json = $obj | ConvertTo-Json -Depth 6
    [IO.File]::WriteAllText($path, $json, (New-Object Text.UTF8Encoding($false)))
}

# ---------------------------------------------------------------- определение железа
function Get-NvidiaSmi {
    $cands = @(
        (Join-Path $env:WINDIR 'Sysnative\nvidia-smi.exe'),
        (Join-Path $env:WINDIR 'System32\nvidia-smi.exe'),
        (Join-Path $env:ProgramFiles 'NVIDIA Corporation\NVSMI\nvidia-smi.exe')
    )
    if ($env:ProgramW6432) { $cands += (Join-Path $env:ProgramW6432 'NVIDIA Corporation\NVSMI\nvidia-smi.exe') }
    foreach ($c in $cands) { if ($c -and (Test-Path -LiteralPath $c)) { return $c } }
    $cmd = Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    return $null
}

function Invoke-Quiet([string]$exe, [string[]]$argList) {
    # запуск консольной утилиты, stdout строками; ошибки не прерывают скрипт
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $exe @argList 2>$null
        if ($LASTEXITCODE -ne 0) { return $null }
        return @($out)
    } catch { return $null } finally { $ErrorActionPreference = $old }
}

function Get-WebView2Version {
    $guid = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'
    $keys = @(
        "HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\$guid",
        "HKLM:\SOFTWARE\Microsoft\EdgeUpdate\Clients\$guid",
        "HKCU:\Software\Microsoft\EdgeUpdate\Clients\$guid"
    )
    foreach ($k in $keys) {
        try {
            $v = (Get-ItemProperty -LiteralPath $k -Name pv -ErrorAction Stop).pv
            if ($v -and $v -ne '0.0.0.0') { return [string]$v }
        } catch { }
    }
    return ''
}

function Get-SystemInfo {
    $info = [ordered]@{
        arch = 'x64'; win_build = 0; win11 = $false
        gpus = @(); best = $null; flavor = 'cpu'; status = 'ok'
        nvidia_driver = ''; nvidia_driver_major = 0; webview2 = ''
        messages = @(); driver_url = ''
    }
    # архитектура (по процессору, а не по разрядности текущего процесса)
    try {
        $cpuArch = @(Get-CimInstance Win32_Processor -ErrorAction Stop)[0].Architecture
        switch ([int]$cpuArch) { 9 { $info.arch = 'x64' } 12 { $info.arch = 'arm64' } 5 { $info.arch = 'arm' } 0 { $info.arch = 'x86' } default { $info.arch = "other$cpuArch" } }
    } catch {
        $pa = $env:PROCESSOR_ARCHITEW6432
        if (-not $pa) { $pa = $env:PROCESSOR_ARCHITECTURE }
        if ($pa -eq 'ARM64') { $info.arch = 'arm64' } elseif ($pa -eq 'x86') { $info.arch = 'x86' }
    }
    $info.win_build = [Environment]::OSVersion.Version.Build
    $info.win11 = ($info.win_build -ge 22000)
    $info.webview2 = Get-WebView2Version
    $info['vcredist'] = (Test-VCRedist)

    # все видеоадаптеры (WMI)
    $gpus = @()
    try {
        foreach ($v in @(Get-CimInstance Win32_VideoController -ErrorAction Stop)) {
            $pnp = [string]$v.PNPDeviceID
            $vendor = 'other'
            if ($pnp -match 'VEN_10DE') { $vendor = 'nvidia' }
            elseif ($pnp -match 'VEN_1002|VEN_1022') { $vendor = 'amd' }
            elseif ($pnp -match 'VEN_8086') { $vendor = 'intel' }
            elseif ([string]$v.AdapterCompatibility -match 'NVIDIA') { $vendor = 'nvidia' }
            elseif ([string]$v.AdapterCompatibility -match 'AMD|ATI|Advanced Micro') { $vendor = 'amd' }
            elseif ([string]$v.AdapterCompatibility -match 'Intel') { $vendor = 'intel' }
            $ram = 0
            try { $ram = [int64]$v.AdapterRAM } catch { }
            if ($ram -lt 0) { $ram = $ram + 4GB }  # AdapterRAM — uint32, ограничен 4 ГБ
            $gpus += [ordered]@{ name = ([string]$v.Name).Trim(); vendor = $vendor; vram_mb = [int]($ram / 1MB); driver = [string]$v.DriverVersion; cc = ''; source = 'wmi' }
        }
    } catch { }

    # уточнение NVIDIA через nvidia-smi (точная память, драйвер, compute capability)
    $smi = Get-NvidiaSmi
    $nv = @()
    if ($smi) {
        $rows = Invoke-Quiet $smi @('--query-gpu=name,driver_version,memory.total,compute_cap', '--format=csv,noheader,nounits')
        $withCC = $true
        if (-not $rows) { $rows = Invoke-Quiet $smi @('--query-gpu=name,driver_version,memory.total', '--format=csv,noheader,nounits'); $withCC = $false }
        foreach ($r in @($rows)) {
            if (-not $r) { continue }
            $p = @(([string]$r).Split(',') | ForEach-Object { $_.Trim() })
            if ($p.Count -lt 3) { continue }
            $cc = ''
            if ($withCC -and $p.Count -ge 4) { $cc = $p[3] }
            $mem = 0
            [void][int]::TryParse($p[2], [ref]$mem)
            $nv += [ordered]@{ name = $p[0]; vendor = 'nvidia'; vram_mb = $mem; driver = $p[1]; cc = $cc; source = 'nvidia-smi' }
        }
    }
    if ($nv.Count -gt 0) {
        $gpus = @($gpus | Where-Object { $_.vendor -ne 'nvidia' }) + $nv
        $info.nvidia_driver = [string]$nv[0].driver
        $maj = 0
        [void][int]::TryParse(($info.nvidia_driver -split '\.')[0], [ref]$maj)
        $info.nvidia_driver_major = $maj
    }
    $info.gpus = @($gpus)

    # классификация каждой карты
    $best = $null; $bestScore = -1
    foreach ($g in $gpus) {
        $n = $g.name
        $fl = ''; $score = 0; $note = ''
        if ($g.vendor -eq 'nvidia') {
            $ccv = 0.0
            if ($g.cc) { [void][double]::TryParse($g.cc, [Globalization.NumberStyles]::Float, [Globalization.CultureInfo]::InvariantCulture, [ref]$ccv) }
            if ($ccv -gt 0) {
                if ($ccv -ge 7.5) { $fl = 'nvidia' } else { $fl = 'nvidia_cu126' }
            } elseif ($n -match 'RTX|GTX\s*16\d\d|\bT4\b|\bA\d{2,4}\b|\bL\d{1,2}\b|\bH\d{3}\b') { $fl = 'nvidia' }
            elseif ($n -match 'GTX|Quadro|Tesla|TITAN|GeForce') { $fl = 'nvidia_cu126' }
            else { $fl = 'nvidia' }
            $score = 3000 + $g.vram_mb
        } elseif ($g.vendor -eq 'amd') {
            if ($n -match 'RX\s*(7[0-9]{3}|9[0-9]{3})|R9700|W7[0-9]{3}|8060S|8050S') { $fl = 'amd'; $score = 2000 + $g.vram_mb }
            elseif ($n -match 'Radeon') { $fl = 'amd'; $note = 'unsupported'; $score = 500 }
        } elseif ($g.vendor -eq 'intel') {
            if ($n -match '\bArc\b') { $fl = 'intel'; $score = 1500 + $g.vram_mb }
        }
        $g['flavor'] = $fl
        $g['note'] = $note
        if ($fl -and $score -gt $bestScore) { $best = $g; $bestScore = $score }
    }
    $info.best = $best

    $msgs = @()
    if ($info.arch -ne 'x64') {
        $info.status = 'arm'
        $info.flavor = 'cpu'
        $msgs += 'Этот компьютер на процессоре ARM64 (например, NVIDIA RTX Spark / Snapdragon). Для ARM64 у движка ComfyUI пока нет сборки, поэтому генерация на этом ПК невозможна (видеокарта не будет использоваться).'
    } elseif (-not $best) {
        $info.status = 'cpu'
        $info.flavor = 'cpu'
        $msgs += 'Подходящая видеокарта (NVIDIA, AMD Radeon RX 7000/9000 или Intel Arc) не найдена. Генерация будет идти на процессоре — это ОЧЕНЬ медленно: минуты–часы на одну картинку, видео практически невозможно.'
    } else {
        $info.flavor = $best.flavor
        switch ($best.flavor) {
            'nvidia' {
                $info.driver_url = 'https://www.nvidia.com/ru-ru/drivers/'
                if ($info.nvidia_driver_major -eq 0) {
                    $info.status = 'warn'
                    $msgs += 'Не удалось узнать версию драйвера NVIDIA (nvidia-smi не отвечает). Для движка нужен драйвер 580 или новее (поддержка CUDA 13). Установите свежий драйвер NVIDIA.'
                } elseif ($info.nvidia_driver_major -lt 580) {
                    $info.status = 'warn'
                    $msgs += ('Драйвер NVIDIA {0} устарел: движку нужен драйвер 580 или новее (поддержка CUDA 13). Обновите драйвер — иначе генерация не запустится.' -f $info.nvidia_driver)
                }
            }
            'nvidia_cu126' {
                $info.driver_url = 'https://www.nvidia.com/ru-ru/drivers/'
                $msgs += ('Видеокарта {0} — старое поколение (GTX 10 и старше). Будет установлена «наследная» версия движка (CUDA 12.6). Новые видеомодели на ней работают медленно, многие не поместятся в память.' -f $best.name)
                if ($info.nvidia_driver_major -gt 0 -and $info.nvidia_driver_major -lt 528) {
                    $info.status = 'warn'
                    $msgs += ('Драйвер NVIDIA {0} слишком старый — нужен 528 или новее. Обновите драйвер.' -f $info.nvidia_driver)
                }
            }
            'amd' {
                $info.status = 'warn'
                $info.driver_url = 'https://www.amd.com/ru/support/download/drivers.html'
                $msgs += 'Видеокарта AMD Radeon: движок для AMD требует Windows 11 и свежий драйвер AMD (Adrenalin), поддерживаются только карты RDNA 3/4 (RX 7000/9000 и т.п.). Работает медленнее и проверен хуже, чем на NVIDIA.'
                if (-not $info.win11) { $msgs += 'У вас не Windows 11 — движок для AMD, скорее всего, не запустится.' }
                if ($best.note -eq 'unsupported') { $msgs += ('Карта {0} не входит в список поддерживаемых — генерация может не работать. Тогда выберите вариант «Только процессор».' -f $best.name) }
            }
            'intel' {
                $info.status = 'warn'
                $info.driver_url = 'https://www.intel.com/content/www/us/en/download/785597/intel-arc-iris-xe-graphics-windows.html'
                $msgs += 'Видеокарта Intel Arc: нужен свежий драйвер Intel Graphics. Работает медленнее и проверен хуже, чем на NVIDIA.'
            }
        }
    }
    if (-not $info.vcredist -and $info.arch -eq 'x64') { $msgs += 'Не найден Microsoft Visual C++ Redistributable x64 — он будет установлен (может появиться запрос администратора).' }
    if (-not $info.webview2) { $msgs += 'Компонент Microsoft Edge WebView2 не найден — он будет скачан и установлен автоматически.' }
    $info.messages = @($msgs)
    return $info
}

function Get-ArchiveName([string]$fl) {
    switch ($fl) {
        'nvidia'       { return 'ComfyUI_windows_portable_nvidia.7z' }
        'nvidia_cu126' { return 'ComfyUI_windows_portable_nvidia_cu126.7z' }
        'amd'          { return 'ComfyUI_windows_portable_amd.7z' }
        'intel'        { return 'ComfyUI_windows_portable_intel.7z' }
        # для режима «только процессор» берём основную сборку и запускаем с --cpu
        default        { return 'ComfyUI_windows_portable_nvidia.7z' }
    }
}

# ---------------------------------------------------------------- загрузка с докачкой
function Initialize-Net {
    try {
        $p = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        try { $p = $p -bor [Net.SecurityProtocolType]'Tls13' } catch { }
        [Net.ServicePointManager]::SecurityProtocol = $p
    } catch { }
    try { [Net.WebRequest]::DefaultWebProxy.Credentials = [Net.CredentialCache]::DefaultNetworkCredentials } catch { }
}

function Get-HttpStatus($ex) {
    try {
        $e = $ex
        while ($e) {
            if ($e -is [Net.WebException] -and $e.Response) { return [int]([Net.HttpWebResponse]$e.Response).StatusCode }
            $e = $e.InnerException
        }
    } catch { }
    return 0
}

function Save-Download([string]$url, [string]$dest, [string]$title) {
    $part = "$dest.part"
    $maxAttempts = 40
    for ($attempt = 1; $attempt -le $maxAttempts; $attempt++) {
        Pump
        $have = [int64]0
        if (Test-Path -LiteralPath $part) { $have = (Get-Item -LiteralPath $part).Length }
        $resp = $null; $stream = $null; $fs = $null
        try {
            $req = [Net.HttpWebRequest]::Create($url)
            $req.UserAgent = 'GenStudio-Setup/1.0'
            $req.AllowAutoRedirect = $true
            $req.Timeout = 30000
            $req.ReadWriteTimeout = 60000
            if ($have -gt 0) { $req.AddRange([int64]$have) }
            try {
                $resp = [Net.HttpWebResponse]$req.GetResponse()
            } catch {
                if ((Get-HttpStatus $_.Exception) -eq 416 -and $have -gt 0) {
                    # всё уже скачано ранее
                    Say ('{0}: файл уже скачан полностью.' -f $title)
                    Move-Item -LiteralPath $part -Destination $dest -Force
                    return
                }
                throw
            }
            $code = [int]$resp.StatusCode
            $total = [int64]-1
            if ($code -eq 206) {
                $cr = [string]$resp.Headers['Content-Range']
                if ($cr -match '/(\d+)\s*$') { $total = [int64]$Matches[1] }
                $mode = [IO.FileMode]::Append
            } else {
                if ($have -gt 0) { Say ('{0}: сервер не поддерживает докачку — начинаю заново.' -f $title) }
                $have = 0
                $total = $resp.ContentLength
                $mode = [IO.FileMode]::Create
            }
            if ($attempt -eq 1 -or $have -gt 0) {
                if ($have -gt 0) { Say ('{0}: продолжаю с {1} из {2}.' -f $title, (Format-MB $have), (Format-MB $total)) }
                else { Say ('{0}: загрузка {1}…' -f $title, (Format-MB $total)) }
            }
            # место на диске
            $free = [int64]-1; $droot = ''
            try {
                $droot = [IO.Path]::GetPathRoot([IO.Path]::GetFullPath($dest))
                $free = (New-Object IO.DriveInfo($droot)).AvailableFreeSpace
            } catch { $free = -1 }
            if ($free -ge 0 -and $total -gt 0 -and $free -lt ($total - $have + 256MB)) {
                throw ('Недостаточно места на диске {0}: свободно {1}, нужно ещё {2}.' -f $droot, (Format-MB $free), (Format-MB ($total - $have)))
            }

            $stream = $resp.GetResponseStream()
            $fs = New-Object IO.FileStream($part, $mode, [IO.FileAccess]::Write, [IO.FileShare]::Read)
            $buf = New-Object byte[] (1MB)
            $sw = [Diagnostics.Stopwatch]::StartNew()
            $lastPrint = 0.0; $lastPct = -1; $startHave = $have; $lastGui = 0.0
            while ($true) {
                $n = $stream.Read($buf, 0, $buf.Length)
                if ($n -le 0) { break }
                $fs.Write($buf, 0, $n)
                $have += $n
                $t = $sw.Elapsed.TotalSeconds
                if ($script:Form -and ($t - $lastGui) -ge 0.15) { $lastGui = $t; Pump }
                $pct = -1
                if ($total -gt 0) { $pct = [int][Math]::Floor(100.0 * $have / $total) }
                if (($t - $lastPrint) -ge 0.5) {
                    $speed = 0.0
                    if ($t -gt 0) { $speed = ($have - $startHave) / $t }
                    $eta = -1
                    if ($speed -gt 0 -and $total -gt 0) { $eta = ($total - $have) / $speed }
                    if ($pct -ge 0) {
                        Status ('{0}: {1}% · {2} / {3} · {4:N1} МБ/с · ~{5}' -f $title, $pct, (($have / 1MB).ToString('N0', $script:RuCulture)), (Format-MB $total), ($speed / 1MB), (Format-Time $eta))
                        Set-Progress $pct
                        # в журнал — раз в 10 %
                        if ([int]($pct / 10) -gt [int]([Math]::Max($lastPct, 0) / 10) -or $lastPct -lt 0) { Write-Log ('загрузка {0}: {1}%' -f $title, $pct) }
                    } else {
                        Status ('{0}: {1} · {2:N1} МБ/с' -f $title, (Format-MB $have), ($speed / 1MB))
                    }
                    $lastPrint = $t; $lastPct = $pct
                }
            }
            $fs.Close(); $fs = $null
            $secs = $sw.Elapsed.TotalSeconds
            $stream.Close(); $stream = $null
            $resp.Close(); $resp = $null
            if ($total -gt 0 -and $have -lt $total) { throw ('соединение оборвалось ({0} из {1})' -f (Format-MB $have), (Format-MB $total)) }
            if ($total -gt 0 -and $have -gt $total) { Remove-Item -LiteralPath $part -Force; throw 'размер файла не совпал — скачиваю заново' }
            Move-Item -LiteralPath $part -Destination $dest -Force
            Say ('{0}: загружено {1} за {2}.' -f $title, (Format-MB $have), (Format-Time $secs))
            Set-Progress 100
            return
        } catch [OperationCanceledException] {
            throw
        } catch {
            $msg = $_.Exception.Message
            $status = Get-HttpStatus $_.Exception
            if ($status -eq 404 -or $status -eq 403) { throw ('Файл недоступен на сервере (HTTP {0}): {1}' -f $status, $url) }
            if ($msg -like 'Недостаточно места*') { throw }
            if ($attempt -ge $maxAttempts) { throw ('Не удалось скачать {0}: {1}' -f $title, $msg) }
            $wait = [Math]::Min(5 * $attempt, 30)
            Say ('Сбой загрузки ({0}). Повтор {1}/{2} через {3} с — уже скачанное сохранится.' -f $msg, $attempt, $maxAttempts, $wait)
            $until = (Get-Date).AddSeconds($wait)
            while ((Get-Date) -lt $until) { Start-Sleep -Milliseconds 200; Pump }
        } finally {
            if ($fs) { $fs.Close() }
            if ($stream) { $stream.Close() }
            if ($resp) { $resp.Close() }
        }
    }
}

# ---------------------------------------------------------------- запуск утилит с выводом в лог
function Invoke-Tool([string]$exe, [string]$arguments, [string]$label, [switch]$SevenZipProgress) {
    $tmpLog = Join-Path ([IO.Path]::GetTempPath()) ('genstudio_{0}.log' -f [Guid]::NewGuid().ToString('N'))
    $cmdArgs = '/d /s /c ""{0}" {1} > "{2}" 2>&1"' -f $exe, $arguments, $tmpLog
    $psi = New-Object Diagnostics.ProcessStartInfo
    $psi.FileName = Join-Path $env:WINDIR 'System32\cmd.exe'
    $psi.Arguments = $cmdArgs
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.EnvironmentVariables['PYTHONIOENCODING'] = 'utf-8'
    $psi.EnvironmentVariables['PIP_DISABLE_PIP_VERSION_CHECK'] = '1'
    Write-Log ('> {0} {1}' -f $exe, $arguments)
    $p = [Diagnostics.Process]::Start($psi)
    $pos = [int64]0; $carry = ''; $lastPct = -1
    $enc = New-Object Text.UTF8Encoding($false)
    try {
        while ($true) {
            $exited = $p.WaitForExit(300)
            Pump
            if (Test-Path -LiteralPath $tmpLog) {
                $fs = $null
                try {
                    $fs = New-Object IO.FileStream($tmpLog, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite)
                    if ($fs.Length -gt $pos) {
                        [void]$fs.Seek($pos, [IO.SeekOrigin]::Begin)
                        $len = [int]($fs.Length - $pos)
                        $bytes = New-Object byte[] $len
                        $read = $fs.Read($bytes, 0, $len)
                        $pos += $read
                        $chunk = $carry + $enc.GetString($bytes, 0, $read)
                        if ($SevenZipProgress) {
                            $ms = [regex]::Matches($chunk, '(\d{1,3})%')
                            if ($ms.Count -gt 0) {
                                $pct = [int]$ms[$ms.Count - 1].Groups[1].Value
                                if ($pct -ne $lastPct) {
                                    Status ('{0}: {1}%' -f $label, $pct); Set-Progress $pct; $lastPct = $pct
                                }
                            }
                            $carry = ''
                            foreach ($ln in ($chunk -split "[`r`n`b]+")) {
                                if ($ln -match 'ERROR|Error|Ошибка|Can not|Cannot') { Say $ln.Trim() }
                            }
                        } else {
                            $parts = $chunk -split "`r?`n"
                            $carry = $parts[$parts.Count - 1]
                            for ($i = 0; $i -lt $parts.Count - 1; $i++) {
                                $ln = $parts[$i].Trim()
                                if ($ln) { Say ('  ' + $ln) }
                            }
                        }
                    }
                } catch { } finally { if ($fs) { $fs.Close() } }
            }
            if ($exited) { break }
        }
        if ($carry.Trim() -and -not $SevenZipProgress) { Say ('  ' + $carry.Trim()) }
        $p.WaitForExit()
        return $p.ExitCode
    } catch {
        try { if (-not $p.HasExited) { $p.Kill() } } catch { }
        throw
    } finally {
        Remove-Item -LiteralPath $tmpLog -Force -ErrorAction SilentlyContinue
    }
}

# ---------------------------------------------------------------- вспомогательное для движка
function Test-EngineDir([string]$dir) {
    if (-not $dir) { return $false }
    return ((Test-Path -LiteralPath (Join-Path $dir 'python_embeded\python.exe')) -and
            (Test-Path -LiteralPath (Join-Path $dir 'ComfyUI\main.py')))
}

function Test-IsLink([string]$path) {
    if (-not (Test-Path -LiteralPath $path)) { return $false }
    $it = Get-Item -LiteralPath $path -Force
    return [bool]($it.Attributes -band [IO.FileAttributes]::ReparsePoint)
}

function Remove-EngineDir([string]$path) {
    if (-not (Test-Path -LiteralPath $path)) { return }
    if (Test-IsLink $path) {
        # ссылка (junction) на чужую папку ComfyUI — удаляем ТОЛЬКО ссылку, не содержимое
        [IO.Directory]::Delete($path, $false)
    } else {
        Remove-Item -LiteralPath $path -Recurse -Force
    }
}

function Stop-EngineProcesses([string]$engineDir, [int]$timeoutSec) {
    # ждём, пока завершатся процессы, запущенные из папки движка (приложение и ComfyUI)
    $prefix = ([IO.Path]::GetFullPath($engineDir)).TrimEnd('\') + '\'
    $deadline = (Get-Date).AddSeconds($timeoutSec)
    while ($true) {
        $procs = @()
        try {
            $procs = @(Get-CimInstance Win32_Process -ErrorAction Stop | Where-Object {
                $_.ExecutablePath -and $_.Name -match '^(python|pythonw|GenStudio|7za)\.exe$' -and
                $_.ExecutablePath.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) })
        } catch { }
        if ($procs.Count -eq 0) { return }
        if ((Get-Date) -ge $deadline) {
            Say ('Закрываю оставшиеся процессы движка ({0})…' -f $procs.Count)
            foreach ($pr in $procs) { try { Stop-Process -Id $pr.ProcessId -Force -ErrorAction Stop } catch { } }
            Start-Sleep -Seconds 2
            return
        }
        Start-Sleep -Milliseconds 500; Pump
    }
}

function Get-RunBatInfo([string]$engineDir, [string]$fl) {
    # из run_*.bat портативки берём доп. аргументы и переменные окружения для запуска ComfyUI
    $res = [ordered]@{ run_bat = ''; extra_args = @(); env = [ordered]@{} }
    $bats = @(Get-ChildItem -LiteralPath $engineDir -Filter 'run_*.bat' -File -ErrorAction SilentlyContinue)
    $pref = @('run_nvidia_gpu.bat')
    switch ($fl) {
        'amd'   { $pref = @('run_amd_gpu.bat') }
        'intel' { $pref = @('run_intel_gpu.bat') }
        'cpu'   { $pref = @('run_cpu.bat', 'run_nvidia_gpu.bat') }
    }
    $bat = $null
    foreach ($n in $pref) { $bat = $bats | Where-Object { $_.Name -ieq $n } | Select-Object -First 1; if ($bat) { break } }
    if (-not $bat) { $bat = $bats | Where-Object { $_.Name -notmatch 'fast|fp16|update' } | Select-Object -First 1 }
    if (-not $bat) { $bat = $bats | Select-Object -First 1 }
    if (-not $bat) { return $res }
    $res.run_bat = $bat.Name
    foreach ($line in (Get-Content -LiteralPath $bat.FullName -ErrorAction SilentlyContinue)) {
        $l = $line.Trim()
        if ($l -match '^(?i)set\s+"?([A-Za-z_][A-Za-z0-9_]*)=([^"]*)"?\s*$') { $res.env[$Matches[1]] = $Matches[2] }
        elseif ($l -match 'main\.py(.*)$') {
            foreach ($a in ($Matches[1].Trim() -split '\s+')) {
                if (-not $a) { continue }
                if ($a -in @('--windows-standalone-build', 'pause')) { continue }
                $res.extra_args += $a
            }
        }
    }
    return $res
}

function Get-ComfyVersion([string]$engineDir) {
    $f = Join-Path $engineDir 'ComfyUI\comfyui_version.py'
    if (Test-Path -LiteralPath $f) {
        $t = Get-Content -LiteralPath $f -Raw
        if ($t -match '__version__\s*=\s*["'']([^"'']+)["'']') { return $Matches[1] }
    }
    return ''
}

function Register-AppPath([string]$engineDir, [string]$appDir) {
    # 1) genstudio.pth в site-packages — чтобы "python -m genstudio" находил пакет
    $sp = Join-Path $engineDir 'python_embeded\Lib\site-packages'
    if (-not (Test-Path -LiteralPath $sp)) { New-Item -ItemType Directory -Path $sp -Force | Out-Null }
    [IO.File]::WriteAllText((Join-Path $sp 'genstudio.pth'), $appDir + "`r`n", (New-Object Text.UTF8Encoding($false)))
    # 2) если в python3xx._pth выключен site (тогда .pth не читаются) — добавляем путь прямо в _pth
    foreach ($pth in @(Get-ChildItem -LiteralPath (Join-Path $engineDir 'python_embeded') -Filter 'python*._pth' -File -ErrorAction SilentlyContinue)) {
        $lines = @(Get-Content -LiteralPath $pth.FullName)
        $siteOn = @($lines | Where-Object { $_.Trim() -eq 'import site' }).Count -gt 0
        $already = @($lines | Where-Object { $_.Trim() -ieq $appDir }).Count -gt 0
        if (-not $siteOn -and -not $already) {
            Add-Content -LiteralPath $pth.FullName -Value $appDir -Encoding Default
            Write-Log ('Путь к приложению добавлен в {0}' -f $pth.FullName)
        }
    }
}

function Install-PipPackages([string]$engineDir) {
    $py = Join-Path $engineDir 'python_embeded\python.exe'
    for ($try = 1; $try -le 3; $try++) {
        Say 'Установка компонентов окна приложения (pywebview, psutil)…'
        Set-Progress -1
        $rc = Invoke-Tool $py '-s -m pip install --upgrade --no-warn-script-location --disable-pip-version-check pywebview psutil' 'pip'
        if ($rc -eq 0) { return }
        Say ('pip завершился с ошибкой (код {0}).' -f $rc)
        if ($try -lt 3) { Say 'Повторяю через 5 секунд…'; Start-Sleep -Seconds 5 }
    }
    throw 'Не удалось установить pywebview/psutil. Проверьте подключение к интернету и запустите установку движка ещё раз.'
}

function Install-WebView2 {
    $v = Get-WebView2Version
    if ($v) { Say ('Microsoft Edge WebView2 уже установлен ({0}).' -f $v); return $true }
    Initialize-Net
    $tmp = Join-Path ([IO.Path]::GetTempPath()) 'GenStudio_WebView2'
    New-Item -ItemType Directory -Path $tmp -Force | Out-Null
    $exe = Join-Path $tmp 'MicrosoftEdgeWebview2Setup.exe'
    Remove-Item -LiteralPath $exe -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath "$exe.part" -Force -ErrorAction SilentlyContinue
    Save-Download 'https://go.microsoft.com/fwlink/p/?LinkId=2124703' $exe 'WebView2'
    Say 'Установка Microsoft Edge WebView2 Runtime…'
    $p = Start-Process -FilePath $exe -ArgumentList '/silent /install' -PassThru -Wait
    Remove-Item -LiteralPath $exe -Force -ErrorAction SilentlyContinue
    $v = Get-WebView2Version
    if ($v) { Say ('WebView2 установлен ({0}).' -f $v); return $true }
    Say ('Не удалось установить WebView2 (код {0}). Установите его вручную: https://developer.microsoft.com/microsoft-edge/webview2/' -f $p.ExitCode)
    return $false
}

function Test-VCRedist {
    foreach ($k in @('HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64',
                     'HKLM:\SOFTWARE\WOW6432Node\Microsoft\VisualStudio\14.0\VC\Runtimes\x64')) {
        try { if ((Get-ItemProperty -LiteralPath $k -Name Installed -ErrorAction Stop).Installed -eq 1) { return $true } } catch { }
    }
    # 64-битная System32 (из 32-битного процесса — через Sysnative)
    $sys = Join-Path $env:WINDIR 'System32'
    if (Test-Path -LiteralPath (Join-Path $env:WINDIR 'Sysnative')) { $sys = Join-Path $env:WINDIR 'Sysnative' }
    return ((Test-Path -LiteralPath (Join-Path $sys 'msvcp140.dll')) -and (Test-Path -LiteralPath (Join-Path $sys 'vcruntime140_1.dll')))
}

function Install-VCRedist {
    if (Test-VCRedist) { Say 'Microsoft Visual C++ Redistributable x64 уже установлен.'; return $true }
    Initialize-Net
    $tmp = Join-Path ([IO.Path]::GetTempPath()) 'GenStudio_VCRedist'
    New-Item -ItemType Directory -Path $tmp -Force | Out-Null
    $exe = Join-Path $tmp 'vc_redist.x64.exe'
    Remove-Item -LiteralPath $exe -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath "$exe.part" -Force -ErrorAction SilentlyContinue
    Save-Download 'https://aka.ms/vc14/vc_redist.x64.exe' $exe 'Visual C++ Redistributable'
    Say 'Установка Microsoft Visual C++ Redistributable x64 (Windows может запросить разрешение администратора)…'
    $code = -1
    try {
        $p = Start-Process -FilePath $exe -ArgumentList '/install /quiet /norestart' -Verb RunAs -PassThru -Wait
        $code = $p.ExitCode
    } catch { Say ('Установка отменена или недоступна: {0}' -f $_.Exception.Message) }
    Remove-Item -LiteralPath $exe -Force -ErrorAction SilentlyContinue
    # 3010 = установлено, нужна перезагрузка; 1638 = уже есть более новая версия
    if ((Test-VCRedist) -or $code -eq 0 -or $code -eq 3010 -or $code -eq 1638) { Say 'Visual C++ Redistributable установлен.'; return $true }
    Say ('Не удалось установить Visual C++ Redistributable (код {0}). Установите вручную: https://aka.ms/vc14/vc_redist.x64.exe' -f $code)
    return $false
}

# ---------------------------------------------------------------- установка движка
function Install-Engine {
    if (-not $InstallDir) { throw 'Не указан -InstallDir.' }
    $root = [IO.Path]::GetFullPath($InstallDir).TrimEnd('\')
    $engine = Join-Path $root 'engine'
    $appDir = Join-Path $root 'app'
    $toolsDir = Join-Path $root 'tools'
    # 7za.exe x64: архив портативки сжат LZMA2 со словарём 768 МБ — 32-битному 7zr может не хватить памяти
    $sevenZip = $null
    foreach ($c in @((Join-Path $toolsDir '7za.exe'), (Join-Path $PSScriptRoot '7za.exe'))) {
        if (Test-Path -LiteralPath $c) { $sevenZip = $c; break }
    }

    $sys = $null
    $fl = $Flavor
    if ($fl -eq 'auto') {
        Say 'Определяю видеокарту…'
        $sys = Get-SystemInfo
        $fl = $sys.flavor
        $gname = 'нет'
        if ($sys.best) { $gname = $sys.best.name }
        Say ('Видеокарта: {0}; вариант движка: {1}' -f $gname, $fl)
        foreach ($m in $sys.messages) { Say ('! ' + $m) }
    }

    if ($WaitPid -gt 0) {
        Say 'Жду закрытия GenStudio…'
        try { $wp = Get-Process -Id $WaitPid -ErrorAction Stop; while (-not $wp.HasExited) { Start-Sleep -Milliseconds 300; Pump } } catch { }
    }

    New-Item -ItemType Directory -Path $root -Force | Out-Null
    $usedSource = $Source
    $archiveName = ''

    if ($Source -eq 'keep') {
        if (-not (Test-EngineDir $engine)) { throw 'Установленный движок не найден — выберите загрузку.' }
        Say 'Оставляю уже установленный движок.'
    }
    elseif ($Source -eq 'external') {
        $ext = [IO.Path]::GetFullPath($ExternalDir).TrimEnd('\')
        if (-not (Test-EngineDir $ext)) { throw ('В папке {0} нет python_embeded\python.exe и ComfyUI\main.py — это не ComfyUI portable.' -f $ext) }
        if ($ext -ieq $engine) {
            Say 'Движок уже на месте.'
        } else {
            Stop-EngineProcesses $engine 20
            Remove-EngineDir $engine
            Say ('Подключаю существующий ComfyUI: {0}' -f $ext)
            try {
                New-Item -ItemType Junction -Path $engine -Target $ext | Out-Null
            } catch {
                throw ('Не удалось создать ссылку на папку {0}: {1}. Папка должна быть на локальном диске (не сетевом).' -f $ext, $_.Exception.Message)
            }
        }
    }
    else {
        $archiveName = Get-ArchiveName $fl
        $dl = Join-Path $root '_download'
        New-Item -ItemType Directory -Path $dl -Force | Out-Null
        $archive = Join-Path $dl $archiveName
        Initialize-Net
        if (Test-Path -LiteralPath $archive) {
            Say ('Архив движка уже скачан: {0}' -f $archiveName)
        } else {
            # старые недокачки другого варианта движка больше не нужны
            Get-ChildItem -LiteralPath $dl -Filter '*.part' -File -ErrorAction SilentlyContinue |
                Where-Object { $_.Name -ne "$archiveName.part" } | Remove-Item -Force -ErrorAction SilentlyContinue
            Save-Download ("{0}/{1}" -f $BaseUrl.TrimEnd('/'), $archiveName) $archive 'Движок ComfyUI'
        }

        $extract = Join-Path $root '_extract'
        if (Test-Path -LiteralPath $extract) { Remove-Item -LiteralPath $extract -Recurse -Force }
        New-Item -ItemType Directory -Path $extract -Force | Out-Null
        if (-not $sevenZip) { throw ('Не найден распаковщик 7za.exe в {0}' -f $toolsDir) }
        try {
            $droot = [IO.Path]::GetPathRoot($root)
            $free = (New-Object IO.DriveInfo($droot)).AvailableFreeSpace
        } catch { $free = -1 }
        if ($free -ge 0 -and $free -lt 5GB) {
            throw ('Для распаковки движка нужно около 5 ГБ свободного места на диске {0}, свободно {1}.' -f $droot, (Format-MB $free))
        }
        Say 'Распаковка движка (несколько минут)…'
        $rc = Invoke-Tool $sevenZip ('x "{0}" -o"{1}" -y -bso0 -bsp1 -bse1' -f $archive, $extract) 'Распаковка движка' -SevenZipProgress
        $newEngine = $null
        if (Test-EngineDir $extract) { $newEngine = $extract }
        else {
            foreach ($d in @(Get-ChildItem -LiteralPath $extract -Directory)) { if (Test-EngineDir $d.FullName) { $newEngine = $d.FullName; break } }
        }
        if ($rc -ne 0 -or -not $newEngine) {
            Remove-Item -LiteralPath $extract -Recurse -Force -ErrorAction SilentlyContinue
            # архив, скорее всего, повреждён — удаляем, чтобы следующая попытка скачала его заново
            Remove-Item -LiteralPath $archive -Force -ErrorAction SilentlyContinue
            throw ('Ошибка распаковки (код {0}). Архив удалён — запустите установку ещё раз, он скачается заново.' -f $rc)
        }

        Stop-EngineProcesses $engine 60
        $old = $null
        if (Test-Path -LiteralPath $engine) {
            if (Test-IsLink $engine) { [IO.Directory]::Delete($engine, $false) }
            else {
                $old = Join-Path $root ('engine.old_{0}' -f (Get-Date -Format 'yyyyMMddHHmmss'))
                Rename-Item -LiteralPath $engine -NewName (Split-Path $old -Leaf)
            }
        }
        Move-Item -LiteralPath $newEngine -Destination $engine
        Remove-Item -LiteralPath $extract -Recurse -Force -ErrorAction SilentlyContinue
        if ($old) {
            Say 'Удаляю предыдущую версию движка…'
            try { Remove-Item -LiteralPath $old -Recurse -Force } catch { Say ('Не удалось удалить {0} — удалите вручную.' -f $old) }
        }
        if (-not $KeepArchive) { Remove-Item -LiteralPath $archive -Force -ErrorAction SilentlyContinue }
        Remove-Item -LiteralPath $dl -Force -ErrorAction SilentlyContinue  # только если пустая
    }

    Install-PipPackages $engine
    Register-AppPath $engine $appDir

    $run = Get-RunBatInfo $engine $fl
    $extra = @($run.extra_args)
    if ($fl -eq 'cpu' -and ($extra -notcontains '--cpu')) { $extra += '--cpu' }
    $gpuName = ''
    if ($sys -and $sys.best) { $gpuName = $sys.best.name }
    $engineReal = $engine
    if (Test-IsLink $engine) { $engineReal = [IO.Path]::GetFullPath($ExternalDir).TrimEnd('\') }
    $state = [ordered]@{
        flavor = $fl
        source = $usedSource
        engine_dir = $engine
        engine_target = $engineReal
        archive = $archiveName
        comfyui_version = (Get-ComfyVersion $engine)
        run_bat = $run.run_bat
        extra_args = @($extra)
        env = $run.env
        gpu = $gpuName
        installed_at = (Get-Date -Format 's')
    }
    Write-JsonFile (Join-Path $script:AppData 'engine.json') $state
    Say ('Движок готов (вариант: {0}, ComfyUI {1}).' -f $fl, $state.comfyui_version)
}

# ---------------------------------------------------------------- точка входа
$exitCode = 0
try {
    Write-Log ('==== engine_setup.ps1 -Action {0} -Flavor {1} -Source {2} -InstallDir "{3}"' -f $Action, $Flavor, $Source, $InstallDir)
    switch ($Action) {
        'Detect' {
            $info = Get-SystemInfo
            if ($OutFile -and $OutFile.ToLower().EndsWith('.json')) {
                Write-JsonFile $OutFile $info
            } else {
                $sb = New-Object Text.StringBuilder
                [void]$sb.AppendLine('#GenStudio')
                [void]$sb.AppendLine('ARCH=' + $info.arch)
                [void]$sb.AppendLine('WINBUILD=' + $info.win_build)
                [void]$sb.AppendLine('FLAVOR=' + $info.flavor)
                [void]$sb.AppendLine('STATUS=' + $info.status)
                $bn = ''
                if ($info.best) { $bn = $info.best.name }
                [void]$sb.AppendLine('GPU=' + $bn)
                $all = @($info.gpus | ForEach-Object { $_.name }) -join '; '
                [void]$sb.AppendLine('GPUS=' + $all)
                [void]$sb.AppendLine('NVDRIVER=' + $info.nvidia_driver)
                [void]$sb.AppendLine('NVDRIVERMAJOR=' + $info.nvidia_driver_major)
                [void]$sb.AppendLine('WEBVIEW2=' + $info.webview2)
                $vc = '0'
                if ($info.vcredist) { $vc = '1' }
                [void]$sb.AppendLine('VCREDIST=' + $vc)
                [void]$sb.AppendLine('DRIVERURL=' + $info.driver_url)
                $i = 0
                foreach ($m in $info.messages) { $i++; [void]$sb.AppendLine(('MSG{0}={1}' -f $i, $m)) }
                [void]$sb.AppendLine('MSGCOUNT=' + $i)
                if ($OutFile) { [IO.File]::WriteAllText($OutFile, $sb.ToString(), [Text.Encoding]::Unicode) }
                else { [Console]::Out.Write($sb.ToString()) }
            }
        }
        'WebView2' {
            if (-not (Install-WebView2)) { $exitCode = 1 }
        }
        'VCRedist' {
            if (-not (Install-VCRedist)) { $exitCode = 1 }
        }
        'Stop' {
            if ($InstallDir) { Stop-EngineProcesses $InstallDir 5 }
        }
        'Paths' {
            $md = ''; $sizeMb = 0
            $cfgPath = Join-Path $script:AppData 'config.json'
            if (Test-Path -LiteralPath $cfgPath) {
                try {
                    $cfg = [IO.File]::ReadAllText($cfgPath, [Text.Encoding]::UTF8) | ConvertFrom-Json
                    if ($cfg.PSObject.Properties.Name -contains 'models_dir' -and $cfg.models_dir) { $md = [string]$cfg.models_dir }
                } catch { Write-Log ('config.json не прочитан: ' + $_.Exception.Message) }
            }
            if ($md -and (Test-Path -LiteralPath $md)) {
                try { $sizeMb = [int64]((Get-ChildItem -LiteralPath $md -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object -Property Length -Sum).Sum / 1MB) } catch { }
            } else { $md = '' }
            $txt = "#GenStudio`r`nMODELS=$md`r`nMODELSMB=$sizeMb`r`n"
            if ($OutFile) { [IO.File]::WriteAllText($OutFile, $txt, [Text.Encoding]::Unicode) } else { [Console]::Out.Write($txt) }
        }
        'Install' {
            if ($Gui) { Show-Gui }
            Install-Engine
            if ($Gui) { Close-Gui 'Движок установлен. GenStudio сейчас запустится.' $true }
            if ($Relaunch -and $InstallDir) {
                $exe = Join-Path $InstallDir 'GenStudio.exe'
                if (Test-Path -LiteralPath $exe) { Start-Process -FilePath $exe }
            }
        }
    }
} catch [OperationCanceledException] {
    Say 'Установка движка отменена. Уже скачанная часть сохранена — при следующем запуске загрузка продолжится.'
    Close-Gui 'Установка движка отменена. Скачанная часть сохранена — загрузка продолжится при следующем запуске.' $false
    $exitCode = 2
} catch {
    $m = $_.Exception.Message
    Say ('ОШИБКА: ' + $m)
    Write-Log ($_ | Out-String)
    Close-Gui ('Не удалось установить движок:' + "`n`n" + $m + "`n`n" + 'Подробности: ' + $script:LogPath) $false
    $exitCode = 1
}
exit $exitCode
