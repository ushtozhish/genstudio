; GenStudio — установщик (NSIS 3, Modern UI 2, русский язык)
;
; Собирается build.sh (Linux, makensis из conda-forge) и .github/workflows/build.yml (Windows).
; Ожидаемые определения (makensis -D...):
;   VERSION   — 1.0.0
;   STAGE     — папка со сборочными файлами: GenStudio.exe, GenStudio.ico, 7za.exe,
;               engine_setup.ps1, installer-header.bmp, installer-welcome.bmp, app\genstudio\...
;   OUTFILE   — путь итогового GenStudio-Setup.exe
;
; Ключи тихой установки (для CI/администраторов):
;   /S                    — тихо
;   /ENGINE=auto|nvidia|nvidia_cu126|amd|intel|cpu   — вариант движка (по умолчанию auto)
;   /SOURCE=download|keep|external                   — откуда взять движок (по умолчанию download/keep)
;   /EXTERNAL=<папка ComfyUI_windows_portable>       — для /SOURCE=external
;   /NOWEBVIEW2 /NOVCREDIST                          — пропустить установку этих компонентов
;   /D=<папка установки>                             — должна быть последней (стандарт NSIS)

Unicode true
ManifestDPIAware true
ManifestSupportedOS all
RequestExecutionLevel user
SetCompressor /SOLID lzma
SetCompressorDictSize 64

!ifndef VERSION
  !define VERSION "1.0.0"
!endif
!ifndef STAGE
  !error "Нужно определить STAGE (makensis -DSTAGE=...)"
!endif
!ifndef OUTFILE
  !define OUTFILE "GenStudio-Setup.exe"
!endif

!define APPNAME     "GenStudio"
!define PUBLISHER   "GenStudio"
!define UNINST_KEY  "Software\Microsoft\Windows\CurrentVersion\Uninstall\GenStudio"
!define APP_KEY     "Software\GenStudio"
!define DRIVER_URL_DEFAULT "https://www.nvidia.com/ru-ru/drivers/"

Name "${APPNAME}"
Caption "Установка ${APPNAME} ${VERSION}"
UninstallCaption "Удаление ${APPNAME}"
OutFile "${OUTFILE}"
InstallDir "$LOCALAPPDATA\Programs\${APPNAME}"
InstallDirRegKey HKCU "${APP_KEY}" "InstallDir"
BrandingText "${APPNAME} ${VERSION}"
ShowInstDetails show
ShowUninstDetails show

VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=1049 "ProductName" "${APPNAME}"
VIAddVersionKey /LANG=1049 "CompanyName" "${PUBLISHER}"
VIAddVersionKey /LANG=1049 "FileDescription" "Установка ${APPNAME}"
VIAddVersionKey /LANG=1049 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1049 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=1049 "LegalCopyright" "${PUBLISHER}"

!include "MUI2.nsh"
!include "nsDialogs.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!include "WinVer.nsh"
!include "FileFunc.nsh"
!include "WinMessages.nsh"

; ------------------------------------------------------------------ интерфейс
!define MUI_ICON   "${STAGE}\GenStudio.ico"
!define MUI_UNICON "${STAGE}\GenStudio.ico"
!define MUI_HEADERIMAGE
!define MUI_HEADERIMAGE_RIGHT
!define MUI_HEADERIMAGE_BITMAP   "${STAGE}\installer-header.bmp"
!define MUI_HEADERIMAGE_UNBITMAP "${STAGE}\installer-header.bmp"
!define MUI_WELCOMEFINISHPAGE_BITMAP   "${STAGE}\installer-welcome.bmp"
!define MUI_UNWELCOMEFINISHPAGE_BITMAP "${STAGE}\installer-welcome.bmp"
!define MUI_ABORTWARNING
!define MUI_ABORTWARNING_TEXT "Прервать установку GenStudio? Уже скачанная часть движка сохранится, и при повторном запуске загрузка продолжится."
!define MUI_FINISHPAGE_NOAUTOCLOSE
!define MUI_UNFINISHPAGE_NOAUTOCLOSE

!define MUI_WELCOMEPAGE_TITLE "Установка GenStudio ${VERSION}"
!define MUI_WELCOMEPAGE_TEXT "GenStudio — генерация фото и видео open-weight моделями прямо на вашем компьютере.$\r$\n$\r$\nУстановщик проверит видеокарту и драйвер, скачает движок (около 2 ГБ, загрузка продолжается после обрыва связи) и установит приложение.$\r$\n$\r$\nМодели выбираются и скачиваются после установки, в самом приложении — на любой диск.$\r$\n$\r$\nНажмите «Далее», чтобы продолжить."
!insertmacro MUI_PAGE_WELCOME
Page custom SysCheckCreate SysCheckLeave
!define MUI_PAGE_CUSTOMFUNCTION_LEAVE DirLeave
!define MUI_DIRECTORYPAGE_TEXT_TOP "Папка для программы и движка (около 6 ГБ). Модели будут храниться отдельно — папку для них вы выберете в приложении.$\r$\n$\r$\nЛучше выбирать путь только из латинских букв, без кириллицы."
!insertmacro MUI_PAGE_DIRECTORY
Page custom EngineCreate EngineLeave
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_TITLE "GenStudio установлен"
!define MUI_FINISHPAGE_TEXT "Установка завершена.$\r$\n$\r$\nПри первом запуске мастер поможет выбрать папку для моделей (на любом диске), подключить уже скачанные модели и выбрать новые — с подсказками, что подойдёт вашему компьютеру."
!define MUI_FINISHPAGE_RUN "$INSTDIR\GenStudio.exe"
!define MUI_FINISHPAGE_RUN_PARAMETERS "--setup"
!define MUI_FINISHPAGE_RUN_TEXT "Запустить GenStudio и выбрать модели"
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "Russian"

; ------------------------------------------------------------------ переменные
Var PS            ; путь к 64-битному powershell.exe
Var Detected      ; 1 — проверка уже выполнена
Var DArch
Var DFlavor       ; рекомендованный вариант движка
Var DStatus       ; ok | warn | cpu | arm
Var DGpu
Var DGpus
Var DNvDriver
Var DWebView2
Var DVCRedist
Var DDriverUrl
Var DMsgs
Var Flavor        ; выбранный вариант движка
Var EngSource     ; download | external | keep
Var ExtDir
Var ArmAccepted
Var SkipWV2
Var SkipVC

; элементы страниц
Var hFlavorList
Var hRadDownload
Var hRadExternal
Var hRadKeep
Var hExtText
Var hExtBrowse
Var hDrvLink

; ------------------------------------------------------------------ вспомогательные функции
; Проверка пути на символы вне ASCII. Вход: $0 = путь. Выход: $1 = 1, если есть не-ASCII.
Function IsNonAscii
  StrCpy $1 0
  ; WC_NO_BEST_FIT_CHARS (0x400) + кодовая страница US-ASCII (20127): lpUsedDefaultChar = 1, если что-то не переводится
  System::Call 'kernel32::WideCharToMultiByte(i 20127, i 0x400, w r0, i -1, p 0, i 0, p 0, *i 0 r1) i .r2'
  ${If} $1 != 0
    StrCpy $1 1
  ${EndIf}
FunctionEnd

Function FindPowerShell
  ${If} ${FileExists} "$WINDIR\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
    StrCpy $PS "$WINDIR\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
  ${Else}
    StrCpy $PS "$SYSDIR\WindowsPowerShell\v1.0\powershell.exe"
  ${EndIf}
FunctionEnd

; Разбор файла key=value (UTF-16 LE) из engine_setup.ps1 -Action Detect
Function ParseDetect
  StrCpy $DMsgs ""
  ClearErrors
  FileOpen $4 "$PLUGINSDIR\detect.txt" r
  ${If} ${Errors}
    Return
  ${EndIf}
  ${Do}
    ClearErrors
    FileReadUTF16LE $4 $5
    ${If} ${Errors}
      ${Break}
    ${EndIf}
    ; убрать перевод строки
    ${Do}
      StrCpy $6 $5 1 -1
      ${If} $6 == "$\n"
      ${OrIf} $6 == "$\r"
        StrCpy $5 $5 -1
      ${Else}
        ${Break}
      ${EndIf}
    ${Loop}
    ; найти '='
    StrLen $7 $5
    StrCpy $8 0
    ${Do}
      ${If} $8 >= $7
        StrCpy $8 -1
        ${Break}
      ${EndIf}
      StrCpy $6 $5 1 $8
      ${If} $6 == "="
        ${Break}
      ${EndIf}
      IntOp $8 $8 + 1
    ${Loop}
    ${If} $8 > 0
      StrCpy $6 $5 $8          ; ключ
      IntOp $8 $8 + 1
      StrCpy $9 $5 "" $8       ; значение
      ${Select} $6
        ${Case} "ARCH"
          StrCpy $DArch $9
        ${Case} "FLAVOR"
          StrCpy $DFlavor $9
        ${Case} "STATUS"
          StrCpy $DStatus $9
        ${Case} "GPU"
          StrCpy $DGpu $9
        ${Case} "GPUS"
          StrCpy $DGpus $9
        ${Case} "NVDRIVER"
          StrCpy $DNvDriver $9
        ${Case} "WEBVIEW2"
          StrCpy $DWebView2 $9
        ${Case} "VCREDIST"
          StrCpy $DVCRedist $9
        ${Case} "DRIVERURL"
          StrCpy $DDriverUrl $9
        ${Default}
          StrCpy $0 $6 3
          ${If} $0 == "MSG"
          ${AndIf} $6 != "MSGCOUNT"
            ${If} $DMsgs == ""
              StrCpy $DMsgs "• $9"
            ${Else}
              StrCpy $DMsgs "$DMsgs$\r$\n• $9"
            ${EndIf}
          ${EndIf}
      ${EndSelect}
    ${EndIf}
  ${Loop}
  FileClose $4
FunctionEnd

Function RunDetect
  ${If} $Detected == 1
    Return
  ${EndIf}
  StrCpy $DFlavor "cpu"
  StrCpy $DStatus "cpu"
  StrCpy $DVCRedist "0"
  Delete "$PLUGINSDIR\detect.txt"
  nsExec::Exec '"$PS" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$PLUGINSDIR\engine_setup.ps1" -Action Detect -OutFile "$PLUGINSDIR\detect.txt"'
  Pop $0
  Call ParseDetect
  ${If} $DFlavor == ""
    StrCpy $DFlavor "cpu"
  ${EndIf}
  ${If} ${IsNativeARM64}
    StrCpy $DArch "arm64"
    StrCpy $DFlavor "cpu"
    StrCpy $DStatus "arm"
  ${EndIf}
  ${If} $Flavor == ""
  ${OrIf} $Flavor == "auto"
    StrCpy $Flavor $DFlavor
  ${EndIf}
  StrCpy $Detected 1
FunctionEnd

; ------------------------------------------------------------------ инициализация
Function .onInit
  InitPluginsDir
  File "/oname=$PLUGINSDIR\engine_setup.ps1" "${STAGE}\engine_setup.ps1"
  Call FindPowerShell
  StrCpy $Detected 0
  StrCpy $ArmAccepted 0

  ; ключи командной строки
  ${GetParameters} $R0
  ClearErrors
  ${GetOptions} $R0 "/ENGINE=" $R1
  ${IfNot} ${Errors}
    StrCpy $Flavor $R1
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/SOURCE=" $R1
  ${IfNot} ${Errors}
    StrCpy $EngSource $R1
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/EXTERNAL=" $R1
  ${IfNot} ${Errors}
    StrCpy $ExtDir $R1
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/NOWEBVIEW2" $R1
  ${IfNot} ${Errors}
    StrCpy $SkipWV2 1
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/NOVCREDIST" $R1
  ${IfNot} ${Errors}
    StrCpy $SkipVC 1
  ${EndIf}

  ${IfNot} ${AtLeastWin10}
    MessageBox MB_OK|MB_ICONSTOP "GenStudio работает только в Windows 10 и Windows 11 (64-бит)." /SD IDOK
    Abort
  ${EndIf}

  ${If} ${IsNativeARM64}
    MessageBox MB_YESNO|MB_ICONEXCLAMATION|MB_DEFBUTTON2 "Этот компьютер работает на процессоре ARM64 (например, NVIDIA RTX Spark / N1X или Snapdragon).$\r$\n$\r$\nДвижок генерации (ComfyUI) пока не выпускается для ARM64, поэтому генерировать фото и видео на этом ПК не получится — видеокарта использоваться не будет.$\r$\n$\r$\nРекомендуем отменить установку.$\r$\n$\r$\nВсё равно установить (только процессор, в режиме эмуляции — крайне медленно)?" /SD IDNO IDYES arm_yes
    Abort
    arm_yes:
    StrCpy $ArmAccepted 1
    StrCpy $Flavor "cpu"
  ${ElseIfNot} ${IsNativeAMD64}
    MessageBox MB_OK|MB_ICONSTOP "GenStudio требует 64-битную Windows для процессоров x64 (Intel/AMD)." /SD IDOK
    Abort
  ${EndIf}

  ; путь по умолчанию с кириллицей (имя пользователя Windows по-русски) → C:\GenStudio
  ReadRegStr $R2 HKCU "${APP_KEY}" "InstallDir"
  ${If} $R2 == ""
  ${AndIf} $INSTDIR == "$LOCALAPPDATA\Programs\${APPNAME}"
    StrCpy $0 $INSTDIR
    Call IsNonAscii
    ${If} $1 == 1
      ${GetRoot} "$WINDIR" $R3
      StrCpy $INSTDIR "$R3\${APPNAME}"
    ${EndIf}
  ${EndIf}

  ; при тихой установке страницы не показываются — проверяем железо сразу
  ${If} ${Silent}
    Call RunDetect
    ${If} $EngSource == ""
      StrCpy $EngSource "download"
    ${EndIf}
  ${EndIf}
FunctionEnd

; ------------------------------------------------------------------ страница «Проверка компьютера»
Function SysCheckCreate
  ${IfNot} $Detected == 1
    Banner::show /set 76 "Проверка компьютера…" "Определяю видеокарту и драйвер"
    Call RunDetect
    Banner::destroy
  ${EndIf}

  !insertmacro MUI_HEADER_TEXT "Проверка компьютера" "Видеокарта, драйвер и вариант движка"
  nsDialogs::Create 1018
  Pop $0
  ${If} $0 == error
    Abort
  ${EndIf}

  ${If} $DGpu == ""
    StrCpy $1 "не найдена (подходящая для генерации)"
  ${Else}
    StrCpy $1 $DGpu
  ${EndIf}
  ${NSD_CreateLabel} 0 0 100% 12u "Видеокарта: $1"
  Pop $0
  ${If} $DGpus != ""
  ${AndIf} $DGpus != $DGpu
    ${NSD_CreateLabel} 0 12u 100% 12u "Все адаптеры: $DGpus"
    Pop $0
  ${EndIf}
  ${If} $DNvDriver != ""
    StrCpy $1 "Драйвер NVIDIA: $DNvDriver"
  ${Else}
    StrCpy $1 ""
  ${EndIf}
  ${If} $DWebView2 != ""
    StrCpy $1 "$1    WebView2: есть"
  ${Else}
    StrCpy $1 "$1    WebView2: будет установлен"
  ${EndIf}
  ${NSD_CreateLabel} 0 24u 100% 12u $1
  Pop $0

  ${NSD_CreateLabel} 0 40u 30% 12u "Вариант движка:"
  Pop $0
  ${NSD_CreateDropList} 30% 38u 70% 80u ""
  Pop $hFlavorList
  ${NSD_CB_AddString} $hFlavorList "NVIDIA RTX 20xx и новее, GTX 16xx (CUDA 13)"
  ${NSD_CB_AddString} $hFlavorList "NVIDIA GTX 10xx и старше (CUDA 12.6)"
  ${NSD_CB_AddString} $hFlavorList "AMD Radeon RX 7000/9000 (Windows 11)"
  ${NSD_CB_AddString} $hFlavorList "Intel Arc"
  ${NSD_CB_AddString} $hFlavorList "Только процессор (очень медленно)"
  ${Select} $Flavor
    ${Case} "nvidia"
      StrCpy $1 0
    ${Case} "nvidia_cu126"
      StrCpy $1 1
    ${Case} "amd"
      StrCpy $1 2
    ${Case} "intel"
      StrCpy $1 3
    ${Default}
      StrCpy $1 4
  ${EndSelect}
  SendMessage $hFlavorList ${CB_SETCURSEL} $1 0

  ${If} $DMsgs == ""
    StrCpy $1 "Всё в порядке: видеокарта подходит, можно продолжать."
  ${Else}
    StrCpy $1 $DMsgs
  ${EndIf}
  nsDialogs::CreateControl EDIT ${DEFAULT_STYLES}|${WS_VSCROLL}|${ES_MULTILINE}|${ES_READONLY}|${ES_AUTOVSCROLL} ${WS_EX_CLIENTEDGE} 0 58u 100% 64u $1
  Pop $0

  ${If} $DDriverUrl != ""
    ${NSD_CreateLink} 0 126u 100% 12u "Открыть страницу загрузки драйвера"
    Pop $hDrvLink
    ${NSD_OnClick} $hDrvLink OnDriverLink
  ${EndIf}

  nsDialogs::Show
FunctionEnd

Function OnDriverLink
  ${If} $DDriverUrl == ""
    StrCpy $DDriverUrl "${DRIVER_URL_DEFAULT}"
  ${EndIf}
  ExecShell "open" "$DDriverUrl"
FunctionEnd

Function SysCheckLeave
  SendMessage $hFlavorList ${CB_GETCURSEL} 0 0 $1
  ${Select} $1
    ${Case} 0
      StrCpy $Flavor "nvidia"
    ${Case} 1
      StrCpy $Flavor "nvidia_cu126"
    ${Case} 2
      StrCpy $Flavor "amd"
    ${Case} 3
      StrCpy $Flavor "intel"
    ${Default}
      StrCpy $Flavor "cpu"
  ${EndSelect}

  ${If} $Flavor == "cpu"
  ${AndIf} $ArmAccepted != 1
    MessageBox MB_YESNO|MB_ICONEXCLAMATION "Генерация на процессоре без видеокарты ОЧЕНЬ медленная: от минут до часов на одну картинку, видео практически невозможно.$\r$\n$\r$\nПродолжить с этим вариантом?" IDYES +2
    Abort
  ${ElseIf} $Flavor != $DFlavor
  ${AndIf} $DFlavor != "cpu"
    MessageBox MB_YESNO|MB_ICONQUESTION "Вы выбрали вариант движка, отличный от рекомендованного для этой видеокарты. С неподходящим вариантом генерация может не запуститься.$\r$\n$\r$\nПродолжить?" IDYES +2
    Abort
  ${EndIf}
FunctionEnd

; ------------------------------------------------------------------ страница папки установки
Function DirLeave
  StrCpy $0 $INSTDIR
  Call IsNonAscii
  ${If} $1 == 1
    MessageBox MB_YESNO|MB_ICONEXCLAMATION "В пути установки есть русские или другие не латинские буквы:$\r$\n$INSTDIR$\r$\n$\r$\nНекоторые компоненты движка (Python-библиотеки) работают с такими путями с ошибками. Рекомендуем выбрать, например, C:\GenStudio.$\r$\n$\r$\nВсё равно установить сюда?" IDYES +2
    Abort
  ${EndIf}
  StrLen $0 $INSTDIR
  ${If} $0 > 120
    MessageBox MB_OK|MB_ICONEXCLAMATION "Слишком длинный путь установки ($0 символов). Выберите папку покороче, например C:\GenStudio."
    Abort
  ${EndIf}
FunctionEnd

; ------------------------------------------------------------------ страница «Движок»
Function EngineCreate
  !insertmacro MUI_HEADER_TEXT "Движок генерации" "ComfyUI работает незаметно, его интерфейс не показывается"
  nsDialogs::Create 1018
  Pop $0

  StrCpy $2 0
  ${If} ${FileExists} "$INSTDIR\engine\python_embeded\python.exe"
  ${AndIf} ${FileExists} "$INSTDIR\engine\ComfyUI\main.py"
    StrCpy $2 1
  ${EndIf}

  ${NSD_CreateRadioButton} 0 0 100% 12u "Скачать движок ComfyUI для этой видеокарты (≈2 ГБ, рекомендуется)"
  Pop $hRadDownload
  ${NSD_OnClick} $hRadDownload EngineRadioChanged
  ${NSD_CreateRadioButton} 0 16u 100% 12u "У меня уже есть ComfyUI portable — использовать его"
  Pop $hRadExternal
  ${NSD_OnClick} $hRadExternal EngineRadioChanged
  ${NSD_CreateText} 12u 30u 70% 12u "$ExtDir"
  Pop $hExtText
  ${NSD_CreateButton} 75% 29u 25% 14u "Обзор…"
  Pop $hExtBrowse
  ${NSD_OnClick} $hExtBrowse EngineBrowse
  ${NSD_CreateLabel} 12u 46u 95% 26u "Нужна папка, в которой лежат python_embeded и ComfyUI. Она не копируется: GenStudio подключится к ней по ссылке и доустановит в её Python пакет pywebview. Вариант движка определяется этой папкой."
  Pop $0

  ${If} $2 == 1
    ${NSD_CreateRadioButton} 0 78u 100% 12u "Оставить уже установленный движок (без загрузки)"
    Pop $hRadKeep
    ${NSD_OnClick} $hRadKeep EngineRadioChanged
  ${Else}
    StrCpy $hRadKeep ""
  ${EndIf}

  ${If} $EngSource == "external"
    ${NSD_Check} $hRadExternal
  ${ElseIf} $EngSource == "keep"
  ${AndIf} $2 == 1
    ${NSD_Check} $hRadKeep
  ${ElseIf} $EngSource == ""
  ${AndIf} $2 == 1
    ${NSD_Check} $hRadKeep
  ${Else}
    ${NSD_Check} $hRadDownload
  ${EndIf}

  ${NSD_CreateLabel} 0 98u 100% 30u "Нужно свободного места: около 8 ГБ при загрузке (архив + распаковка; архив потом удаляется). Если связь оборвётся, загрузка продолжится с того же места — в том числе при повторном запуске установщика."
  Pop $0

  Call EngineRadioChanged
  nsDialogs::Show
FunctionEnd

Function EngineRadioChanged
  ${NSD_GetState} $hRadExternal $0
  ${If} $0 == ${BST_CHECKED}
    EnableWindow $hExtText 1
    EnableWindow $hExtBrowse 1
  ${Else}
    EnableWindow $hExtText 0
    EnableWindow $hExtBrowse 0
  ${EndIf}
FunctionEnd

Function EngineBrowse
  ${NSD_GetText} $hExtText $0
  nsDialogs::SelectFolderDialog "Папка ComfyUI_windows_portable (в ней python_embeded и ComfyUI)" $0
  Pop $0
  ${If} $0 != error
    ${NSD_SetText} $hExtText $0
  ${EndIf}
FunctionEnd

Function EngineLeave
  StrCpy $EngSource "download"
  ${NSD_GetState} $hRadExternal $0
  ${If} $0 == ${BST_CHECKED}
    StrCpy $EngSource "external"
  ${EndIf}
  ${If} $hRadKeep != ""
    ${NSD_GetState} $hRadKeep $0
    ${If} $0 == ${BST_CHECKED}
      StrCpy $EngSource "keep"
    ${EndIf}
  ${EndIf}

  ${If} $EngSource == "external"
    ${NSD_GetText} $hExtText $ExtDir
    ; убрать завершающий "\"
    StrCpy $0 $ExtDir 1 -1
    ${If} $0 == "\"
      StrCpy $ExtDir $ExtDir -1
    ${EndIf}
    ${If} ${FileExists} "$ExtDir\ComfyUI_windows_portable\python_embeded\python.exe"
      StrCpy $ExtDir "$ExtDir\ComfyUI_windows_portable"
    ${EndIf}
    ${IfNot} ${FileExists} "$ExtDir\python_embeded\python.exe"
    ${OrIfNot} ${FileExists} "$ExtDir\ComfyUI\main.py"
      MessageBox MB_OK|MB_ICONEXCLAMATION "В папке$\r$\n$ExtDir$\r$\nне найдены python_embeded\python.exe и ComfyUI\main.py.$\r$\n$\r$\nУкажите папку ComfyUI portable (обычно ComfyUI_windows_portable)."
      Abort
    ${EndIf}
    StrCpy $0 $ExtDir 2
    StrCpy $1 $ExtDir 2 1
    ${If} $0 == "\\"
      MessageBox MB_OK|MB_ICONEXCLAMATION "Папка ComfyUI должна быть на локальном диске компьютера, а не в сети."
      Abort
    ${EndIf}
    StrCpy $0 $ExtDir
    Call IsNonAscii
    ${If} $1 == 1
      MessageBox MB_YESNO|MB_ICONEXCLAMATION "В пути к ComfyUI есть не латинские буквы — возможны ошибки движка. Продолжить?" IDYES +2
      Abort
    ${EndIf}
  ${EndIf}

  ; свободное место
  ${GetRoot} "$INSTDIR" $0
  ${DriveSpace} "$0\" "/D=F /S=M" $1
  ${If} $EngSource == "download"
    StrCpy $2 8000
  ${Else}
    StrCpy $2 300
  ${EndIf}
  ${If} $1 != ""
  ${AndIf} $1 < $2
    IntOp $3 $2 / 1000
    MessageBox MB_YESNO|MB_ICONEXCLAMATION "На диске $0 свободно $1 МБ, а нужно около $3 ГБ.$\r$\n$\r$\nОсвободите место или вернитесь назад и выберите другой диск. Всё равно продолжить?" IDYES +2
    Abort
  ${EndIf}
FunctionEnd

; ------------------------------------------------------------------ установка
!macro RunScript ARGS
  ; полоса прогресса страницы установки (элемент 1004 внутреннего диалога) — скрипт двигает её сам
  StrCpy $R8 0
  ${IfNot} ${Silent}
    FindWindow $R7 "#32770" "" $HWNDPARENT
    GetDlgItem $R8 $R7 1004
  ${EndIf}
  nsExec::ExecToLog '"$PS" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$INSTDIR\tools\engine_setup.ps1" ${ARGS} -ProgressHwnd $R8 -Ansi'
!macroend

Section "GenStudio" SecMain
  SectionIn RO
  SetOutPath "$INSTDIR"
  SetOverwrite on

  ${If} $Flavor == ""
    StrCpy $Flavor "auto"
  ${EndIf}
  ${If} $EngSource == ""
    StrCpy $EngSource "download"
  ${EndIf}
  ${If} $EngSource == "download"
  ${AndIf} ${Silent}
    ; тихая переустановка: если движок уже есть и вариант не указан явно — оставить
    ${If} ${FileExists} "$INSTDIR\engine\python_embeded\python.exe"
    ${AndIf} ${FileExists} "$INSTDIR\engine\ComfyUI\main.py"
      ${GetParameters} $R0
      ClearErrors
      ${GetOptions} $R0 "/SOURCE=" $R1
      ${If} ${Errors}
        StrCpy $EngSource "keep"
      ${EndIf}
    ${EndIf}
  ${EndIf}

  DetailPrint "Папка установки: $INSTDIR"
  DetailPrint "Вариант движка: $Flavor, источник: $EngSource"

  ; закрыть запущенные из этой папки процессы (обновление поверх)
  ${If} ${FileExists} "$INSTDIR\tools\engine_setup.ps1"
    !insertmacro RunScript '-Action Stop -InstallDir "$INSTDIR"'
    Pop $0
  ${EndIf}

  ; --- файлы приложения
  DetailPrint "Копирование файлов приложения…"
  File "${STAGE}\GenStudio.exe"
  File "${STAGE}\GenStudio.ico"
  SetOutPath "$INSTDIR\tools"
  File "${STAGE}\7za.exe"
  File "${STAGE}\engine_setup.ps1"
  RMDir /r "$INSTDIR\app\genstudio"
  SetOutPath "$INSTDIR\app"
  File /r "${STAGE}\app\genstudio"
  SetOutPath "$INSTDIR"

  ; --- деинсталлятор и запись в «Программы и компоненты» (до загрузки движка,
  ;     чтобы даже прерванную установку можно было удалить)
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "${APP_KEY}" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${APP_KEY}" "Version" "${VERSION}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayName" "${APPNAME}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINST_KEY}" "Publisher" "${PUBLISHER}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\GenStudio.exe,0"
  WriteRegStr HKCU "${UNINST_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${UNINST_KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoRepair" 1

  ; --- ярлыки
  CreateShortcut "$SMPROGRAMS\GenStudio.lnk" "$INSTDIR\GenStudio.exe" "" "$INSTDIR\GenStudio.ico" 0 SW_SHOWNORMAL "" "GenStudio — генерация фото и видео"
  CreateShortcut "$DESKTOP\GenStudio.lnk" "$INSTDIR\GenStudio.exe" "" "$INSTDIR\GenStudio.ico" 0 SW_SHOWNORMAL "" "GenStudio — генерация фото и видео"

  ; --- Visual C++ Redistributable (нужен PyTorch)
  ${If} $SkipVC != 1
  ${AndIf} $DVCRedist != "1"
    DetailPrint "Проверка Microsoft Visual C++ Redistributable…"
    !insertmacro RunScript '-Action VCRedist'
    Pop $0
    ${If} $0 != 0
      MessageBox MB_OK|MB_ICONEXCLAMATION "Не удалось установить Microsoft Visual C++ Redistributable x64.$\r$\nБез него движок может не запуститься (ошибка c10.dll).$\r$\nУстановите его позже вручную: https://aka.ms/vc14/vc_redist.x64.exe" /SD IDOK
    ${EndIf}
  ${EndIf}

  ; --- WebView2 (окно приложения)
  ${If} $SkipWV2 != 1
  ${AndIf} $DWebView2 == ""
    DetailPrint "Проверка Microsoft Edge WebView2…"
    !insertmacro RunScript '-Action WebView2'
    Pop $0
    ${If} $0 != 0
      MessageBox MB_OK|MB_ICONEXCLAMATION "Не удалось установить Microsoft Edge WebView2 Runtime — без него окно GenStudio не откроется.$\r$\nСкачайте его вручную: https://developer.microsoft.com/microsoft-edge/webview2/" /SD IDOK
    ${EndIf}
  ${EndIf}

  ; --- движок: загрузка (с докачкой) + распаковка + pip + engine.json
  StrCpy $R9 0
  engine_retry:
  IntOp $R9 $R9 + 1
  DetailPrint "Установка движка ComfyUI…"
  ${If} $EngSource == "external"
    !insertmacro RunScript '-Action Install -InstallDir "$INSTDIR" -Flavor $Flavor -Source external -ExternalDir "$ExtDir"'
  ${Else}
    !insertmacro RunScript '-Action Install -InstallDir "$INSTDIR" -Flavor $Flavor -Source $EngSource'
  ${EndIf}
  Pop $0
  ${If} $0 != 0
    DetailPrint "Ошибка установки движка (код $0). Журнал: $APPDATA\GenStudio\engine_setup.log"
    ${If} ${Silent}
      ${If} $R9 < 3
        Sleep 5000
        Goto engine_retry
      ${EndIf}
      SetErrorLevel 3
      Abort "Движок не установлен."
    ${EndIf}
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "Не удалось установить движок ComfyUI (подробности — в окне «Детали» и в файле$\r$\n$APPDATA\GenStudio\engine_setup.log).$\r$\n$\r$\nЧаще всего причина — обрыв интернета или нехватка места на диске. Уже скачанная часть сохранена.$\r$\n$\r$\n«Повтор» — попробовать ещё раз, «Отмена» — прервать установку (её можно запустить снова позже, загрузка продолжится)." IDRETRY engine_retry
    Abort "Установка прервана: движок не установлен."
  ${EndIf}

  ; размер для «Программы и компоненты» — быстрый подсчёт одним вызовом .NET
  ; (встроенный ${GetSize} обходит ~26 тыс. файлов движка по одному и долго «мигает» счётчиком папок)
  SetDetailsPrint textonly
  DetailPrint "Подсчёт занятого места на диске…"
  SetDetailsPrint both
  nsExec::ExecToStack '"$PS" -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command "$$s=[int64]0; foreach($$f in (New-Object IO.DirectoryInfo $\'$INSTDIR$\').EnumerateFiles($\'*$\', [IO.SearchOption]::AllDirectories)) { $$s += $$f.Length }; [int64]($$s / 1KB)"'
  Pop $1
  Pop $0
  ${If} $1 != 0
    StrCpy $0 0
  ${EndIf}
  IntOp $0 $0 + 0
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "${UNINST_KEY}" "EstimatedSize" "$0"
  DetailPrint "Готово."
SectionEnd

; ------------------------------------------------------------------ удаление
Var UnModels
Var UnModelsMB

Function un.onInit
  Call un.FindPowerShell
FunctionEnd

Function un.FindPowerShell
  ${If} ${FileExists} "$WINDIR\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
    StrCpy $PS "$WINDIR\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
  ${Else}
    StrCpy $PS "$SYSDIR\WindowsPowerShell\v1.0\powershell.exe"
  ${EndIf}
FunctionEnd

; чтение MODELS= / MODELSMB= из файла UTF-16
Function un.ParsePaths
  StrCpy $UnModels ""
  StrCpy $UnModelsMB "0"
  ClearErrors
  FileOpen $4 "$PLUGINSDIR\paths.txt" r
  ${If} ${Errors}
    Return
  ${EndIf}
  ${Do}
    ClearErrors
    FileReadUTF16LE $4 $5
    ${If} ${Errors}
      ${Break}
    ${EndIf}
    ${Do}
      StrCpy $6 $5 1 -1
      ${If} $6 == "$\n"
      ${OrIf} $6 == "$\r"
        StrCpy $5 $5 -1
      ${Else}
        ${Break}
      ${EndIf}
    ${Loop}
    StrCpy $6 $5 7
    ${If} $6 == "MODELS="
      StrCpy $UnModels $5 "" 7
    ${EndIf}
    StrCpy $6 $5 9
    ${If} $6 == "MODELSMB="
      StrCpy $UnModelsMB $5 "" 9
    ${EndIf}
  ${Loop}
  FileClose $4
FunctionEnd

!macro UnDelModelSub SUB
  RMDir /r "$UnModels\${SUB}"
!macroend

Section "Uninstall"
  InitPluginsDir
  ; закрыть приложение и движок
  ${If} ${FileExists} "$INSTDIR\tools\engine_setup.ps1"
    DetailPrint "Закрываю GenStudio…"
    nsExec::ExecToLog '"$PS" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$INSTDIR\tools\engine_setup.ps1" -Action Stop -InstallDir "$INSTDIR" -Ansi'
    Pop $0
    nsExec::Exec '"$PS" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$INSTDIR\tools\engine_setup.ps1" -Action Paths -OutFile "$PLUGINSDIR\paths.txt"'
    Pop $0
    Call un.ParsePaths
  ${EndIf}

  ; модели — по умолчанию НЕ удаляем
  ${If} $UnModels != ""
    IntOp $0 $UnModelsMB / 1024
    MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "Удалить также скачанные модели?$\r$\n$\r$\nПапка: $UnModels$\r$\nОбъём: около $0 ГБ$\r$\n$\r$\n«Нет» — модели останутся, и при повторной установке GenStudio их сразу увидит." /SD IDNO IDYES un_del_models
    Goto un_models_done
    un_del_models:
      DetailPrint "Удаление моделей из $UnModels…"
      ; удаляем только стандартные подпапки моделей, а не всю папку (вдруг там есть что-то ещё)
      !insertmacro UnDelModelSub "diffusion_models"
      !insertmacro UnDelModelSub "text_encoders"
      !insertmacro UnDelModelSub "vae"
      !insertmacro UnDelModelSub "checkpoints"
      !insertmacro UnDelModelSub "loras"
      !insertmacro UnDelModelSub "clip_vision"
      !insertmacro UnDelModelSub "latent_upscale_models"
      !insertmacro UnDelModelSub "model_patches"
      !insertmacro UnDelModelSub "unet"
      !insertmacro UnDelModelSub "clip"
      !insertmacro UnDelModelSub "upscale_models"
      !insertmacro UnDelModelSub "controlnet"
      Delete "$UnModels\*.part"
      RMDir "$UnModels"
      ; настройки приложения (файлы верхнего уровня; папки с результатами не трогаем)
      Delete "$APPDATA\GenStudio\config.json"
      Delete "$APPDATA\GenStudio\extra_model_paths.yaml"
      Delete "$APPDATA\GenStudio\catalog_remote.json"
      Delete "$APPDATA\GenStudio\history.json"
    un_models_done:
  ${EndIf}

  ; движок: если это ссылка на чужую папку ComfyUI — удалить только ссылку
  Delete "$INSTDIR\engine\python_embeded\Lib\site-packages\genstudio.pth"
  System::Call 'kernel32::GetFileAttributesW(w "$INSTDIR\engine") i .r0'
  ${If} $0 != -1
    IntOp $1 $0 & 0x400
    ${If} $1 != 0
      DetailPrint "Отключаю внешний ComfyUI (его файлы не удаляются)…"
      RMDir "$INSTDIR\engine"
    ${Else}
      DetailPrint "Удаление движка…"
      RMDir /r "$INSTDIR\engine"
    ${EndIf}
  ${EndIf}

  DetailPrint "Удаление файлов приложения…"
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\tools"
  RMDir /r "$INSTDIR\_download"
  RMDir /r "$INSTDIR\_extract"
  ; остатки прерванной замены движка
  FindFirst $2 $3 "$INSTDIR\engine.old_*"
  ${DoWhile} $3 != ""
    RMDir /r "$INSTDIR\$3"
    FindNext $2 $3
  ${Loop}
  FindClose $2
  Delete "$INSTDIR\GenStudio.exe"
  Delete "$INSTDIR\GenStudio.ico"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"

  Delete "$SMPROGRAMS\GenStudio.lnk"
  Delete "$DESKTOP\GenStudio.lnk"

  ; служебные файлы (движка больше нет)
  Delete "$APPDATA\GenStudio\engine.json"
  Delete "$APPDATA\GenStudio\engine_setup.log"
  Delete "$APPDATA\GenStudio\launcher.log"
  RMDir "$APPDATA\GenStudio"

  DeleteRegKey HKCU "${UNINST_KEY}"
  DeleteRegKey HKCU "${APP_KEY}"
SectionEnd
