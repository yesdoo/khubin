/* khubinw.exe (a window program: Khubin itself and every helper) and bin\khubin.exe (the command for a terminal), both from this file.

   They are Python's own small main program (PC/WinMain.c and Programs/python.c do nothing but call Py_Main) with our name, our icon and
   our manifest. Why not python.exe or pythonw.exe of python.org, which are signed?
   - Task manager, taskbar, the microphone page of the settings and the firewall show the name and icon that stand in the exe: there it
     would say "Python", like every other Python program of the person.
   - The manifest says before the first line of Python that we count in real pixels on every screen (PerMonitorV2).
   - The installer can find out whether we still run, and end us and nobody else: see ALIVE and LEAVE.
   In everything else they should be like python.exe, with which the packages are tested: build.py gives them the same stack
   (3,000,000 bytes; Microsoft's linker alone gives 1 MB, also to every thread) and none of the switches that python.org leaves out.

       khubinw.exe                     ->  python -X utf8 -B -m khubin
       khubinw.exe background          ->  python -X utf8 -B -m khubin background
       khubinw.exe -m khubin.driver    ->  python -X utf8 -B -m khubin.driver

   Only modules of Khubin can be started that way: a signed program that runs any code it is given would be a present for others.
   (python314._pth switches the environment variables of Python off as well.)

   khubin.exe lies in a folder of its own, because that folder stands in the person's PATH: in the main folder every program of the
   computer would find our DLLs. `khubin` alone starts khubinw.exe and gives the terminal back, so closing the terminal ends nothing. */

#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wincred.h>
#include <stdlib.h>
#include <wchar.h>

/* From shobjidl_core.h, which would bring half of COM with it. In shell32. */
__declspec(dllimport) HRESULT WINAPI SetCurrentProcessExplicitAppUserModelID(PCWSTR id);

/* These four are the same in khubin.iss. */
#define APP_ID L"KhubinDesktop.Khubin"      /* taskbar and notifications go by it */
#define ALIVE L"Local\\Khubin.Alive"        /* the installer waits until this is gone */
#define LEAVE L"Local\\Khubin.Leave"        /* and sets this when asking has not helped */
#define KEYS L"Khubin/*"                    /* in the Credential Manager, see khubin/host/win.py */

typedef int(__cdecl *Main)(int, wchar_t **);
static wchar_t folder[32768];               /* of khubinw.exe and python314.dll, with a backslash at its end */
static BOOL nobody_looks;                   /* the installer has started us and waits: no box that waits for a click */

static int complain(DWORD error, const wchar_t *file) {
    /* There is no Python yet, so these are the only sentences of Khubin that stand in C. */
    static wchar_t text[1200];
    const wchar_t *why =
        error == ERROR_SYSTEM_INTEGRITY_POLICY_VIOLATION        /* 4551: Smart App Control, or a policy of the company */
            ? L"Windows (Smart App Control) ไม่ให้เปิดไฟล์ของคู่บิน\r\n"
              L"Smart App Control has blocked a file of Khubin.\r\n\r\nWindows Security > App & browser control > Smart App Control"
            : L"บางส่วนของคู่บินหายไปหรือเสีย ติดตั้งใหม่อีกครั้ง\r\n"
              L"A part of Khubin is missing or damaged. Please install it again.";
    _snwprintf(text, sizeof text / sizeof *text - 1, L"%ls\r\n\r\n%ls (%lu)\r\n", why, file, error);
#ifdef TERMINAL
    static char bytes[4 * sizeof text / sizeof *text];
    HANDLE out = GetStdHandle(STD_ERROR_HANDLE);
    DWORD written;
    if (!WriteConsoleW(out, text, (DWORD)wcslen(text), &written, NULL)) {       /* not a terminal but a file or a pipe */
        int size = WideCharToMultiByte(CP_UTF8, 0, text, -1, bytes, sizeof bytes, NULL, NULL);
        if (size > 1) WriteFile(out, bytes, (DWORD)size - 1, &written, NULL);
    }
#else
    if (!nobody_looks) MessageBoxW(NULL, text, L"Khubin", MB_OK | MB_ICONERROR | MB_SETFOREGROUND);
#endif
    return 70;
}

/* Ends this process when the installer asks for it, even when Python hangs. */
static DWORD WINAPI end_when_asked(LPVOID asked) {
    if (WaitForSingleObject(asked, INFINITE) == WAIT_OBJECT_0) TerminateProcess(GetCurrentProcess(), 0);
    return 0;
}

#ifdef TERMINAL
static int start_the_program(const wchar_t *word) {
    static wchar_t program[32768], line[32800];
    STARTUPINFOW how = {.cb = sizeof how};
    PROCESS_INFORMATION it;
    _snwprintf(program, 32767, L"%lskhubinw.exe", folder);
    _snwprintf(line, 32799, L"\"%ls\"%ls%ls", program, *word ? L" " : L"", word);
    /* Out of the job of the terminal when that lets us, so that nobody ends us together with it. */
    if (!CreateProcessW(program, line, NULL, NULL, FALSE, CREATE_BREAKAWAY_FROM_JOB, NULL, NULL, &how, &it) &&
        !CreateProcessW(program, line, NULL, NULL, FALSE, 0, NULL, NULL, &how, &it)) return complain(GetLastError(), program);
    CloseHandle(it.hThread);
    CloseHandle(it.hProcess);
    return 0;
}
#else
/* The uninstaller, when the person wants their settings to go too. Not in Python: that may be what is broken. */
static int forget_keys(void) {
    CREDENTIALW **found;
    DWORD n = 0;
    if (!CredEnumerateW(KEYS, 0, &n, &found)) return GetLastError() == ERROR_NOT_FOUND ? 0 : 1;
    while (n--) CredDeleteW(found[n]->TargetName, found[n]->Type, 0);
    CredFree(found);
    return 0;
}
#endif

static int run(int argc, wchar_t **argv) {
    static wchar_t dll[32768];
    const wchar_t *first = argc > 1 ? argv[1] : L"";
    DWORD n = GetModuleFileNameW(NULL, folder, 32768);
    wchar_t *end = n && n < 32768 ? wcsrchr(folder, L'\\') : NULL;
    nobody_looks = !wcscmp(first, L"quit");
#ifdef TERMINAL
    if (end) *end = 0, end = wcsrchr(folder, L'\\');            /* out of bin */
#endif
    if (!end) return complain(GetLastError(), folder);
    end[1] = 0;
#ifdef TERMINAL
    if (argc < 2 || (argc == 2 && (!wcscmp(first, L"run") || !wcscmp(first, L"background")))) return start_the_program(first);
    AddDllDirectory(folder);        /* for what the packages need, like msvcp140.dll. Python looks there before it looks in System32 */
#else
    if (argc == 2 && !wcscmp(first, L"--forget-keys")) return forget_keys();
#endif
    _snwprintf(dll, 32767, L"%lspython314.dll", folder);

    /* No SetDllDirectory here: every program that Khubin opens for the person would inherit it. */
    SetCurrentProcessExplicitAppUserModelID(APP_ID);
    CreateMutexW(NULL, FALSE, ALIVE);   /* never closed: Windows does that when the last process of Khubin has ended */
    HANDLE asked = CreateEventW(NULL, TRUE, FALSE, LEAVE);
    HANDLE thread = asked ? CreateThread(NULL, 65536, end_when_asked, asked, STACK_SIZE_PARAM_IS_A_RESERVATION, NULL) : NULL;
    if (thread) CloseHandle(thread);

    HMODULE python = LoadLibraryExW(dll, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
    if (!python) return complain(GetLastError(), dll);
    Main py_main = (Main)(void *)GetProcAddress(python, "Py_Main");
    if (!py_main) return complain(GetLastError(), dll);

    wchar_t **args = calloc((size_t)argc + 7, sizeof *args);
    if (!args) return complain(ERROR_OUTOFMEMORY, dll);
    int k = 0, from = 1;
    args[k++] = argc ? argv[0] : L"khubin";
    args[k++] = L"-X";
    args[k++] = L"utf8";                /* Python 3.14 would read and write files in the code page of the country */
    args[k++] = L"-B";                  /* the compiled files come with the installer: nothing is written into our folder */
    args[k++] = L"-m";
    if (argc > 2 && !wcscmp(first, L"-m") && (!wcscmp(argv[2], L"khubin") || !wcsncmp(argv[2], L"khubin.", 7))) from = 2;
    else args[k++] = L"khubin";
    while (from < argc) args[k++] = argv[from++];
    return py_main(k, args);
}

#ifdef TERMINAL
int wmain(int argc, wchar_t **argv) { return run(argc, argv); }
#else
int WINAPI wWinMain(HINSTANCE self, HINSTANCE before, LPWSTR line, int show) {
    (void)self, (void)before, (void)line, (void)show;
    return run(__argc, __wargv);
}
#endif
