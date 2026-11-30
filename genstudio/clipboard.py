"""«Копировать файл»: кладём файлы в буфер обмена Windows как CF_HDROP (как Ctrl+C в Проводнике),
чтобы их можно было вставить в Проводник, Telegram, Photoshop и т. п. Только ctypes, без pywin32.

CF_HDROP = структура DROPFILES (20 байт) + пути UTF-16LE, каждый с нулём в конце, и ещё один ноль в конце списка.
Дополнительно ставим «Preferred DropEffect» = DROPEFFECT_COPY, чтобы Проводник копировал, а не перемещал.
"""
from __future__ import annotations

import os
import struct
import time
from pathlib import Path

CF_HDROP = 15
GMEM_MOVEABLE = 0x0002
GMEM_ZEROINIT = 0x0040
DROPEFFECT_COPY = 1
DROPFILES_SIZE = 20  # DWORD pFiles; POINT pt (2×LONG); BOOL fNC; BOOL fWide


def build_hdrop(paths: list[str | Path]) -> bytes:
    """Содержимое глобального блока для CF_HDROP: DROPFILES{pFiles=20, pt=(0,0), fNC=0, fWide=1} + список путей."""
    if not paths:
        raise ValueError("нет файлов")
    names = b"".join(str(Path(p)).encode("utf-16-le") + b"\0\0" for p in paths) + b"\0\0"
    return struct.pack("<IiiII", DROPFILES_SIZE, 0, 0, 0, 1) + names


def parse_hdrop(data: bytes) -> list[str]:
    """Обратное к build_hdrop (для тестов и проверки)."""
    off, _x, _y, _nc, wide = struct.unpack("<IiiII", data[:DROPFILES_SIZE])
    if not wide:
        raise ValueError("ожидались пути в UTF-16")
    body = data[off:].decode("utf-16-le")
    out = []
    for part in body.split("\0"):
        if not part:
            break
        out.append(part)
    return out


def copy_files(paths: list[str | Path]) -> None:
    """Положить файлы в буфер обмена Windows (CF_HDROP + Preferred DropEffect=копирование)."""
    if os.name != "nt":
        raise OSError("Копирование файла в буфер обмена доступно только в Windows")
    import ctypes
    from ctypes import wintypes
    files = [str(Path(p).resolve()) for p in paths]
    for f in files:
        if not os.path.isfile(f):
            raise FileNotFoundError(f"Файл не найден: {f}")
    k32, u32 = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("user32", use_last_error=True)
    k32.GlobalAlloc.argtypes, k32.GlobalAlloc.restype = [wintypes.UINT, ctypes.c_size_t], wintypes.HGLOBAL
    k32.GlobalLock.argtypes, k32.GlobalLock.restype = [wintypes.HGLOBAL], wintypes.LPVOID
    k32.GlobalUnlock.argtypes, k32.GlobalUnlock.restype = [wintypes.HGLOBAL], wintypes.BOOL
    k32.GlobalFree.argtypes, k32.GlobalFree.restype = [wintypes.HGLOBAL], wintypes.HGLOBAL
    u32.OpenClipboard.argtypes, u32.OpenClipboard.restype = [wintypes.HWND], wintypes.BOOL
    u32.EmptyClipboard.restype = wintypes.BOOL
    u32.CloseClipboard.restype = wintypes.BOOL
    u32.SetClipboardData.argtypes, u32.SetClipboardData.restype = [wintypes.UINT, wintypes.HANDLE], wintypes.HANDLE
    u32.RegisterClipboardFormatW.argtypes, u32.RegisterClipboardFormatW.restype = [wintypes.LPCWSTR], wintypes.UINT

    def glob(data: bytes):
        h = k32.GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, len(data))
        if not h:
            raise ctypes.WinError(ctypes.get_last_error())
        ptr = k32.GlobalLock(h)
        if not ptr:
            k32.GlobalFree(h)
            raise ctypes.WinError(ctypes.get_last_error())
        ctypes.memmove(ptr, data, len(data))
        k32.GlobalUnlock(h)
        return h

    for _ in range(20):  # буфер может быть ненадолго занят другим приложением
        if u32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        raise OSError("Буфер обмена занят другим приложением — попробуйте ещё раз")
    try:
        u32.EmptyClipboard()
        h = glob(build_hdrop(files))
        if not u32.SetClipboardData(CF_HDROP, h):  # после успеха блок принадлежит системе
            k32.GlobalFree(h)
            raise ctypes.WinError(ctypes.get_last_error())
        fmt = u32.RegisterClipboardFormatW("Preferred DropEffect")
        if fmt:
            h2 = glob(struct.pack("<I", DROPEFFECT_COPY))
            if not u32.SetClipboardData(fmt, h2):
                k32.GlobalFree(h2)
    finally:
        u32.CloseClipboard()
