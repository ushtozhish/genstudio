"""Точка входа: pythonw.exe -m genstudio [--setup] [--headless] [--no-engine --comfy-url URL] [--port N]."""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import threading
import time
import urllib.request
from logging.handlers import RotatingFileHandler

from . import __version__, paths

MUTEX_NAME = "Local\\GenStudio_SingleInstance"
_mutex_handle = None


def setup_logging(debug: bool) -> None:
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if debug else logging.INFO)
    fh = RotatingFileHandler(paths.logs_dir() / "genstudio.log", maxBytes=5_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root.addHandler(fh)
    if sys.stderr and not (os.name == "nt" and sys.executable.lower().endswith("pythonw.exe")):
        sh = logging.StreamHandler()
        sh.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        root.addHandler(sh)


def acquire_single_instance(port: int) -> bool:
    """True — мы единственный экземпляр. Иначе просим работающий показать окно."""
    global _mutex_handle
    if os.name == "nt":
        import ctypes
        k32 = ctypes.windll.kernel32
        _mutex_handle = k32.CreateMutexW(None, False, MUTEX_NAME)
        if k32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            _poke_existing(port)
            return False
        return True
    # на других ОС — по занятому порту API
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=1.5) as r:
            if json.loads(r.read()).get("data", {}).get("app") == "GenStudio":
                _poke_existing(port)
                return False
    except Exception:  # noqa: BLE001
        pass
    return True


def _poke_existing(port: int) -> None:
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/focus", data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=2).read()
    except Exception:  # noqa: BLE001
        pass


def set_app_id() -> None:
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GenStudio.App")
        except Exception:  # noqa: BLE001
            pass


def set_window_icon_win32(title: str, icon_file: str) -> None:
    """WinForms-окно pywebview берёт значок у python.exe — ставим свой через WM_SETICON."""
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.FindWindowW.restype = wintypes.HWND
        hwnd = None
        for _ in range(50):
            hwnd = user32.FindWindowW(None, title)
            if hwnd:
                break
            time.sleep(0.1)
        if not hwnd:
            return
        LR_LOADFROMFILE, IMAGE_ICON, WM_SETICON = 0x10, 1, 0x80
        user32.LoadImageW.restype = wintypes.HANDLE
        big = user32.LoadImageW(None, icon_file, IMAGE_ICON, 256, 256, LR_LOADFROMFILE)
        small = user32.LoadImageW(None, icon_file, IMAGE_ICON, 32, 32, LR_LOADFROMFILE)
        if big:
            user32.SendMessageW(hwnd, WM_SETICON, 1, big)
        if small:
            user32.SendMessageW(hwnd, WM_SETICON, 0, small)
    except Exception:  # noqa: BLE001
        logging.getLogger("genstudio").debug("иконка окна", exc_info=True)


def allow_microphone_win32(window, port: int) -> None:
    """WebView2 (EdgeChromium) без обработчика PermissionRequested может молча отказать в getUserMedia.
    Разрешаем микрофон только нашей локальной странице http://127.0.0.1:<port>; остальным — как решит WebView2."""
    log = logging.getLogger("genstudio")
    if getattr(window, "_gs_mic_hooked", False):
        return
    try:
        from System import Action  # type: ignore  # pythonnet из pywebview
        from Microsoft.Web.WebView2.Core import CoreWebView2PermissionKind, CoreWebView2PermissionState  # type: ignore
        form = window.native
        wv = getattr(form, "webview", None) or getattr(getattr(form, "browser", None), "webview", None)
        if wv is None:
            log.info("микрофон: WebView2 не найден (не EdgeChromium?)")
            return
        origin = f"http://127.0.0.1:{port}/"

        def on_permission(sender, a):
            try:
                if str(a.Uri).startswith(origin) and a.PermissionKind in (
                        CoreWebView2PermissionKind.Microphone, CoreWebView2PermissionKind.ClipboardRead):
                    a.State = CoreWebView2PermissionState.Allow
                    log.info("WebView2: разрешено %s для %s", a.PermissionKind, a.Uri)
            except Exception:  # noqa: BLE001
                log.exception("WebView2: PermissionRequested")

        def hook():
            core = wv.CoreWebView2
            if core is None:
                return
            core.PermissionRequested += on_permission
            window._gs_mic_hooked = True

        form.Invoke(Action(hook))
    except Exception:  # noqa: BLE001
        log.warning("микрофон: не удалось подключить обработчик разрешений WebView2", exc_info=True)


def native_drag_win32(window, files: list[str]) -> bool:
    """Перетаскивание файлов из окна в Проводник/другие программы: WinForms Control.DoDragDrop с DataFormats.FileDrop
    (внутри — OLE DoDragDrop с CF_HDROP). Страница зовёт это на pointerdown по ручке «Перетащить», пока кнопка
    мыши ещё зажата: DoDragDrop сам следит за мышью и завершится при отпускании. Возвращает False, если кнопка
    уже отпущена (короткий щелчок) — тогда ничего не происходит."""
    from System import Action, Array, String  # type: ignore
    from System.Windows.Forms import Control, DataFormats, DataObject, DragDropEffects, MouseButtons  # type: ignore
    form = window.native
    started = threading.Event()
    log = logging.getLogger("genstudio")

    def run():
        try:
            if Control.MouseButtons != MouseButtons.Left:
                return
            started.set()
            data = DataObject(DataFormats.FileDrop, Array[String](list(files)))
            form.DoDragDrop(data, DragDropEffects.Copy)
        except Exception:  # noqa: BLE001
            log.exception("native drag")
        finally:
            started.set()

    form.BeginInvoke(Action(run))
    started.wait(2)
    return True


class JsApi:
    """Методы, доступные из JS как window.pywebview.api.*"""

    # ВАЖНО: pywebview обходит все публичные атрибуты js_api и пробрасывает их в JS.
    # Ссылка на окно в публичном атрибуте приводит к обходу window.native (WinForms/WebView2)
    # из чужого потока, бесконечной рекурсии и зависанию окна. Поэтому только "_"-атрибуты.
    def __init__(self):
        self._window = None
        self._force = False

    def pick_folder(self, start: str = ""):
        import webview
        res = self._window.create_file_dialog(webview.FileDialog.FOLDER, directory=start or "")
        if not res:
            return None
        return res[0] if isinstance(res, (list, tuple)) else res

    def pick_file(self, start: str = "", kind: str = "model"):
        import webview
        types = {"model": ("Файлы моделей (*.safetensors;*.gguf;*.ckpt;*.pt;*.pth)", "Все файлы (*.*)"),
                 "media": ("Картинки и видео (*.png;*.jpg;*.jpeg;*.webp;*.mp4;*.mov;*.webm)", "Все файлы (*.*)")}
        res = self._window.create_file_dialog(webview.FileDialog.OPEN, directory=start or "",
                                             allow_multiple=False, file_types=types.get(kind, ("Все файлы (*.*)",)))
        if not res:
            return None
        return res[0] if isinstance(res, (list, tuple)) else res

    def force_close(self):
        self._force = True
        threading.Thread(target=self._window.destroy, daemon=True).start()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="genstudio", description="GenStudio")
    ap.add_argument("--setup", action="store_true", help="открыть мастер настройки")
    ap.add_argument("--headless", action="store_true", help="без окна: только движок и API-сервер")
    ap.add_argument("--no-engine", action="store_true", help="не запускать движок, работать с уже запущенным ComfyUI")
    ap.add_argument("--comfy-url", default=None, help="адрес уже запущенного ComfyUI (с --no-engine)")
    ap.add_argument("--port", type=int, default=int(os.environ.get("GENSTUDIO_PORT", "8199")))
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args(argv)

    setup_logging(args.debug)
    log = logging.getLogger("genstudio")
    log.info("GenStudio %s, python %s, install=%s", __version__, sys.version.split()[0], paths.install_dir())

    if not acquire_single_instance(args.port):
        log.info("уже запущен — показываем существующее окно")
        return 0

    from .config import Config
    from .server import App, ServerThread, run_forever

    external = None
    if args.no_engine:
        external = args.comfy_url or os.environ.get("GENSTUDIO_COMFY_URL") or "http://127.0.0.1:8188"
    state = App(Config(), external_comfy=external)
    state.force_setup = args.setup

    if args.headless:
        try:
            run_forever(state, port=args.port)
        finally:
            state.shutdown_engine()
        return 0

    set_app_id()
    srv = ServerThread(state, port=args.port)
    srv.start()
    srv.ready.wait(30)
    if srv.error:
        log.error("API-сервер не запустился: %s", srv.error)
        state.shutdown_engine()
        return 1

    import webview

    api = JsApi()
    url = f"http://127.0.0.1:{args.port}/" + ("#setup" if args.setup else "")
    window = webview.create_window("GenStudio", url, js_api=api, width=1440, height=920, min_size=(380, 560),
                                   background_color="#0f1114", text_select=True)
    api._window = window
    state.pick_folder_cb = api.pick_folder

    def focus():
        try:
            window.restore()
            window.show()
            window.on_top = True
            window.on_top = False
        except Exception:  # noqa: BLE001
            pass
    state.focus_cb = focus
    if os.name == "nt":
        state.native_drag_cb = lambda files: native_drag_win32(window, files)

    def quit_app():
        api._force = True
        threading.Thread(target=window.destroy, daemon=True).start()
    state.quit_cb = quit_app

    def on_closing():
        busy = state.gen.busy()
        if busy and not api._force:
            # вопрос показываем в самой странице (из отдельного потока: событие closing приходит в UI-потоке)
            threading.Thread(target=lambda: window.evaluate_js(
                "window.GS && GS.onCloseBlocked && GS.onCloseBlocked()"), daemon=True).start()
            return False
        return True

    window.events.closing += on_closing
    if os.name == "nt":
        window.events.loaded += lambda: allow_microphone_win32(window, args.port)
    icon = paths.icon_path()
    if os.name == "nt":
        window.events.shown += lambda: threading.Thread(
            target=set_window_icon_win32, args=("GenStudio", str(paths.UI_DIR / "icon.ico")), daemon=True).start()

    storage = paths.appdata_dir() / "webview"
    try:
        webview.start(icon=str(icon) if icon.exists() else None, private_mode=False, storage_path=str(storage),
                      debug=args.debug)
    finally:
        log.info("закрытие: остановка движка и сервера")
        try:
            if state.gen.busy() and state.loop:
                import asyncio
                asyncio.run_coroutine_threadsafe(state.gen.stop(), state.loop).result(timeout=5)
        except Exception:  # noqa: BLE001
            pass
        srv.stop()
        state.shutdown_engine()
    return 0


if __name__ == "__main__":
    sys.exit(main())
