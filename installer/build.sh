#!/usr/bin/env bash
# Сборка установщика GenStudio на Linux.
#   ./installer/build.sh            → dist/GenStudio-Setup.exe и dist/GenStudio-Setup.zip
# Переменные окружения:
#   VERSION=1.0.0                  версия
#   TOOLS_DIR=~/.cache/genstudio-build   куда ставить makensis/zig/7zip (через micromamba, conda-forge)
#   MAKENSIS, ZIG, SEVENZIP        явные пути к инструментам (иначе ищутся в TOOLS_DIR/env/bin и PATH)
set -euo pipefail

VERSION="${VERSION:-1.0.0}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
DIST="$ROOT/dist"
BUILD="$ROOT/build/installer"
STAGE="$BUILD/stage"
CACHE="$ROOT/build/cache"
TOOLS_DIR="${TOOLS_DIR:-$HOME/.cache/genstudio-build}"
ENV_DIR="$TOOLS_DIR/env"

log() { printf '\033[1;36m==> %s\033[0m\n' "$*"; }
die() { printf '\033[1;31mОШИБКА: %s\033[0m\n' "$*" >&2; exit 1; }

# ------------------------------------------------------------------ инструменты
find_tool() {  # имя_переменной имя_программы
  local var="$1" prog="$2" val="${!1:-}"
  if [[ -n "$val" && -x "$val" ]]; then echo "$val"; return; fi
  if [[ -x "$ENV_DIR/bin/$prog" ]]; then echo "$ENV_DIR/bin/$prog"; return; fi
  if [[ -x "/home/claude/tools/env/bin/$prog" ]]; then echo "/home/claude/tools/env/bin/$prog"; return; fi
  command -v "$prog" 2>/dev/null || true
}

MAKENSIS="$(find_tool MAKENSIS makensis)"
ZIG="$(find_tool ZIG zig)"
SEVENZIP="$(find_tool SEVENZIP 7zz)"
[[ -z "$SEVENZIP" ]] && SEVENZIP="$(find_tool SEVENZIP 7z)"

if [[ -z "$MAKENSIS" || -z "$ZIG" || -z "$SEVENZIP" ]]; then
  log "Ставлю инструменты сборки (nsis, zig, 7zip) из conda-forge в $TOOLS_DIR"
  mkdir -p "$TOOLS_DIR"
  MM="$TOOLS_DIR/micromamba"
  if [[ ! -x "$MM" ]]; then
    curl -fsSL -o "$MM" https://github.com/mamba-org/micromamba-releases/releases/latest/download/micromamba-linux-64
    chmod +x "$MM"
  fi
  MAMBA_ROOT_PREFIX="$TOOLS_DIR/mamba" "$MM" create -y -q -p "$ENV_DIR" -c conda-forge nsis zig 7zip >/dev/null
  MAKENSIS="$ENV_DIR/bin/makensis"; ZIG="$ENV_DIR/bin/zig"; SEVENZIP="$ENV_DIR/bin/7zz"
fi
python3 -c "import PIL" 2>/dev/null || die "нужен Python 3 с Pillow (pip install pillow)"
log "makensis $("$MAKENSIS" -VERSION), zig $("$ZIG" version)"

rm -rf "$BUILD"
mkdir -p "$STAGE" "$CACHE" "$DIST"

# ------------------------------------------------------------------ 7-Zip x64 (7za.exe)
# Архив ComfyUI portable сжат LZMA2 со словарём 768 МБ + BCJ2 — нужен 64-битный 7za.exe,
# 32-битному 7zr.exe может не хватить адресного пространства.
if [[ ! -f "$CACHE/7za.exe" ]]; then
  log "Скачиваю 7-Zip (x64 7za.exe) с GitHub ip7z/7zip"
  TAG="$(curl -fsSI https://github.com/ip7z/7zip/releases/latest/download/7zr.exe \
        | tr -d '\r' | sed -n 's#^[Ll]ocation: .*/releases/download/\([^/]*\)/7zr.exe#\1#p' | head -1)"
  [[ -n "$TAG" ]] || die "не удалось узнать версию 7-Zip"
  VER="${TAG//./}"
  curl -fsSL -o "$CACHE/7z-extra.7z" "https://github.com/ip7z/7zip/releases/download/$TAG/7z${VER}-extra.7z"
  rm -rf "$CACHE/7z-extra"; mkdir -p "$CACHE/7z-extra"
  "$SEVENZIP" x -y -o"$CACHE/7z-extra" "$CACHE/7z-extra.7z" x64/7za.exe >/dev/null
  cp "$CACHE/7z-extra/x64/7za.exe" "$CACHE/7za.exe"
  echo "$TAG" > "$CACHE/7za.version"
fi
cp "$CACHE/7za.exe" "$STAGE/7za.exe"
log "7za.exe $(cat "$CACHE/7za.version" 2>/dev/null): $(file -b "$STAGE/7za.exe")"

# ------------------------------------------------------------------ иконка и картинки
log "Рисую иконку"
python3 -I "$HERE/make_icon.py" "$STAGE" >/dev/null
UI="$ROOT/genstudio/ui"
if [[ -d "$ROOT/genstudio" ]]; then
  mkdir -p "$UI"
  [[ -e "$UI/icon.png" ]] || cp "$STAGE/GenStudio.png" "$UI/icon.png"
  [[ -e "$UI/icon.ico" ]] || cp "$STAGE/GenStudio.ico" "$UI/icon.ico"
fi

# ------------------------------------------------------------------ запускатель GenStudio.exe
log "Собираю GenStudio.exe (zig cc → x86_64-windows-gnu)"
IFS=. read -r VMAJ VMIN VPAT <<< "$VERSION"
LB="$BUILD/launcher"; mkdir -p "$LB"
cp "$HERE/launcher/launcher.c" "$HERE/launcher/launcher.rc" "$HERE/launcher/launcher.manifest" "$LB/"
cp "$STAGE/GenStudio.ico" "$LB/"
cat > "$LB/version.h" <<EOF
#define VER_MAJOR ${VMAJ:-1}
#define VER_MINOR ${VMIN:-0}
#define VER_PATCH ${VPAT:-0}
#define VER_STRING "${VERSION}"
EOF
export ZIG_GLOBAL_CACHE_DIR="$TOOLS_DIR/zig-cache" ZIG_LOCAL_CACHE_DIR="$BUILD/zig-local"
( cd "$LB" && "$ZIG" cc -target x86_64-windows-gnu -O2 -s -municode -Wl,--subsystem,windows \
    -o GenStudio.exe launcher.c launcher.rc -lshell32 -luser32 )
cp "$LB/GenStudio.exe" "$STAGE/GenStudio.exe"
file -b "$STAGE/GenStudio.exe" | grep -q 'PE32+ executable (GUI) x86-64' || die "GenStudio.exe — не PE32+ GUI"
log "GenStudio.exe: $(file -b "$STAGE/GenStudio.exe"), $(stat -c %s "$STAGE/GenStudio.exe") байт"

# ------------------------------------------------------------------ скрипт движка (UTF-8 с BOM для PowerShell 5.1)
python3 -I - "$HERE/engine_setup.ps1" "$STAGE/engine_setup.ps1" <<'PY'
import sys
src, dst = sys.argv[1], sys.argv[2]
data = open(src, 'rb').read()
if not data.startswith(b'\xef\xbb\xbf'):
    data = b'\xef\xbb\xbf' + data
data = data.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')
open(dst, 'wb').write(data)
PY

# ------------------------------------------------------------------ файлы приложения
[[ -f "$ROOT/genstudio/__init__.py" ]] || die "нет $ROOT/genstudio/__init__.py — пакет приложения не найден"
log "Копирую пакет genstudio"
mkdir -p "$STAGE/app"
python3 -I - "$ROOT/genstudio" "$STAGE/app/genstudio" <<'PY'
import shutil, sys
shutil.copytree(sys.argv[1], sys.argv[2],
                ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '*.pyo', '.pytest_cache', '*.part'))
PY
log "Файлов приложения: $(find "$STAGE/app" -type f | wc -l)"

# ------------------------------------------------------------------ makensis
log "makensis"
OUT="$DIST/GenStudio-Setup.exe"
rm -f "$OUT"
set +e
"$MAKENSIS" -INPUTCHARSET UTF8 -V3 -WX \
  "-DVERSION=$VERSION" "-DSTAGE=$STAGE" "-DOUTFILE=$OUT" \
  "$HERE/genstudio.nsi" > "$BUILD/makensis.log" 2>&1
RC=$?
set -e
grep -E -i 'warning|error|Output:|Install data|Total size' "$BUILD/makensis.log" || true
[[ $RC -eq 0 && -f "$OUT" ]] || { tail -30 "$BUILD/makensis.log"; die "makensis завершился с ошибкой (см. $BUILD/makensis.log)"; }

# ------------------------------------------------------------------ zip
rm -f "$DIST/GenStudio-Setup.zip"
python3 -I - "$OUT" "$DIST/GenStudio-Setup.zip" <<'PY'
import sys, zipfile, os
with zipfile.ZipFile(sys.argv[2], 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    z.write(sys.argv[1], os.path.basename(sys.argv[1]))
PY
log "Готово:"
ls -la "$DIST"
file "$OUT"
