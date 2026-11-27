/*
 * GenStudio.exe — маленький запускатель без консоли.
 *
 * Запускает:
 *   <папка exe>\engine\python_embeded\pythonw.exe -s -X utf8 -c "<bootstrap>" [аргументы]
 * с рабочей папкой <папка exe>\app и переменными PYTHONPATH / GENSTUDIO_APP = <папка exe>\app.
 *
 * Почему не просто "-m genstudio": во встраиваемом Python (python_embeded) лежит файл
 * python3xx._pth, из-за которого интерпретатор работает в изолированном режиме — PYTHONPATH
 * и текущая папка НЕ попадают в sys.path. Поэтому bootstrap сам добавляет папку app в sys.path
 * и запускает пакет ровно как "-m genstudio" (runpy.run_module(..., alter_sys=True)),
 * sys.argv[1:] = аргументы запускателя (например --setup).
 *
 * stdout/stderr Python пишутся в %APPDATA%\GenStudio\launcher.log — если приложение
 * упало в первые секунды, показываем понятное сообщение со ссылкой на этот файл.
 */
#define WIN32_LEAN_AND_MEAN
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#include <windows.h>
#include <shlobj.h>
#include <wchar.h>

#define BIG 32768

static const wchar_t *BOOTSTRAP =
    L"import os,sys,runpy;"
    L"sys.path.insert(0,os.environ['GENSTUDIO_APP']);"
    L"runpy.run_module('genstudio',run_name='__main__',alter_sys=True)";

static void msg(const wchar_t *text) {
    MessageBoxW(NULL, text, L"GenStudio", MB_OK | MB_ICONERROR | MB_SETFOREGROUND);
}

/* Остаток командной строки после имени самого exe (как есть, с кавычками). */
static const wchar_t *args_tail(const wchar_t *cl) {
    const wchar_t *p = cl;
    if (*p == L'"') {
        p++;
        while (*p && *p != L'"') p++;
        if (*p == L'"') p++;
    } else {
        while (*p && *p != L' ' && *p != L'\t') p++;
    }
    while (*p == L' ' || *p == L'\t') p++;
    return p;
}

static int file_exists(const wchar_t *path) {
    DWORD a = GetFileAttributesW(path);
    return a != INVALID_FILE_ATTRIBUTES && !(a & FILE_ATTRIBUTE_DIRECTORY);
}

int WINAPI wWinMain(HINSTANCE hInst, HINSTANCE hPrev, PWSTR lpCmd, int nShow) {
    (void)hInst; (void)hPrev; (void)lpCmd; (void)nShow;
    static wchar_t root[BIG], app[BIG], py[BIG], cmd[BIG], logdir[BIG], logf[BIG], text[BIG];

    DWORD n = GetModuleFileNameW(NULL, root, BIG);
    if (n == 0 || n >= BIG) { msg(L"Не удалось определить папку программы."); return 1; }
    wchar_t *slash = wcsrchr(root, L'\\');
    if (!slash) { msg(L"Не удалось определить папку программы."); return 1; }
    *slash = 0;

    _snwprintf(app, BIG, L"%ls\\app", root);
    _snwprintf(py, BIG, L"%ls\\engine\\python_embeded\\pythonw.exe", root);
    app[BIG - 1] = py[BIG - 1] = 0;

    if (!file_exists(py)) {
        _snwprintf(text, BIG,
            L"Не найден движок GenStudio:\n%ls\n\n"
            L"Похоже, установка не завершилась или папка engine была удалена.\n"
            L"Запустите установщик GenStudio-Setup.exe ещё раз.", py);
        text[BIG - 1] = 0;
        msg(text);
        return 2;
    }
    _snwprintf(text, BIG, L"%ls\\genstudio\\__init__.py", app);
    text[BIG - 1] = 0;
    if (!file_exists(text)) {
        _snwprintf(text, BIG,
            L"Не найдены файлы приложения в папке:\n%ls\\genstudio\n\n"
            L"Запустите установщик GenStudio-Setup.exe ещё раз.", app);
        text[BIG - 1] = 0;
        msg(text);
        return 2;
    }

    SetEnvironmentVariableW(L"GENSTUDIO_APP", app);
    SetEnvironmentVariableW(L"GENSTUDIO_HOME", root);
    SetEnvironmentVariableW(L"PYTHONPATH", app);
    SetEnvironmentVariableW(L"PYTHONIOENCODING", L"utf-8");

    _snwprintf(cmd, BIG, L"\"%ls\" -s -X utf8 -c \"%ls\" %ls", py, BOOTSTRAP, args_tail(GetCommandLineW()));
    cmd[BIG - 1] = 0;

    /* лог stdout/stderr: %APPDATA%\GenStudio\launcher.log */
    HANDLE hLog = INVALID_HANDLE_VALUE;
    logf[0] = 0;
    if (SHGetFolderPathW(NULL, CSIDL_APPDATA | CSIDL_FLAG_CREATE, NULL, 0, logdir) == S_OK) {
        wcsncat(logdir, L"\\GenStudio", BIG - wcslen(logdir) - 1);
        CreateDirectoryW(logdir, NULL);
        _snwprintf(logf, BIG, L"%ls\\launcher.log", logdir);
        logf[BIG - 1] = 0;
        SECURITY_ATTRIBUTES sa = { sizeof(sa), NULL, TRUE };
        hLog = CreateFileW(logf, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                           &sa, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    }

    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    ZeroMemory(&pi, sizeof(pi));
    si.cb = sizeof(si);
    BOOL inherit = FALSE;
    if (hLog != INVALID_HANDLE_VALUE) {
        si.dwFlags = STARTF_USESTDHANDLES;
        si.hStdInput = NULL;
        si.hStdOutput = hLog;
        si.hStdError = hLog;
        inherit = TRUE;
    }

    if (!CreateProcessW(py, cmd, NULL, NULL, inherit, CREATE_NO_WINDOW, NULL, app, &si, &pi)) {
        DWORD e = GetLastError();
        _snwprintf(text, BIG, L"Не удалось запустить GenStudio (ошибка Windows %lu).\n\n%ls", e, py);
        text[BIG - 1] = 0;
        msg(text);
        if (hLog != INVALID_HANDLE_VALUE) CloseHandle(hLog);
        return 3;
    }
    if (hLog != INVALID_HANDLE_VALUE) CloseHandle(hLog);
    AllowSetForegroundWindow(pi.dwProcessId);

    /* Если приложение упало сразу (нет пакетов, ошибка импорта) — сообщаем, а не молчим. */
    DWORD rc = STILL_ACTIVE;
    if (WaitForSingleObject(pi.hProcess, 6000) == WAIT_OBJECT_0) {
        GetExitCodeProcess(pi.hProcess, &rc);
        if (rc != 0) {
            _snwprintf(text, BIG,
                L"GenStudio завершился с ошибкой (код %lu).\n\n"
                L"Подробности в файле:\n%ls\n\n"
                L"Если ошибка повторяется — переустановите GenStudio.", rc, logf[0] ? logf : L"(лог недоступен)");
            text[BIG - 1] = 0;
            msg(text);
        }
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}
