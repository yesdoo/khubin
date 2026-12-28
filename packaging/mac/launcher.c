/* Contents/MacOS/Khubin: the program that macOS starts, that people see in the lists of System Settings, and that every
 * process of Khubin runs in.
 *
 * It is Python itself, inside a program file of our own. Why not simply a script, or the python3 that comes with it:
 *   - macOS writes a permission (microphone, screen, control of the Mac) down for the program file that it started. A script
 *     has no identity of its own: it would be "sh". A python3 would be "python3", the same for everybody's Python.
 *   - sys.executable is this file, so [sys.executable, "-m", "khubin.driver"] works as on Linux, and every helper has the same
 *     signature, name, icon and Info.plist as the app.
 *
 *   Khubin [words]              python -m khubin [words]
 *   Khubin -m khubin.x [words]  a helper process of ours
 *
 * Nothing else: whoever could make this file run other Python code would get the permissions that the person gave to Khubin.
 * For the same reason it throws away the variables that can lead Python to code outside the app, and does without "site".
 *
 * Build on a Mac:  see build.py. The same file compiles on Linux, for the tests of what it does.
 */
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#ifdef __APPLE__
#include <mach-o/dyld.h>
#endif

#ifndef PY_LIB                                          /* the name of the folder of the standard library */
#define PY_LIB "python3.12"
#endif

static int own_path(char *out)                          /* where this file really is; out has PATH_MAX bytes */
{
    char raw[PATH_MAX];
#ifdef __APPLE__
    uint32_t size = sizeof raw;
    if (_NSGetExecutablePath(raw, &size) != 0)
        return -1;
#else
    ssize_t n = readlink("/proc/self/exe", raw, sizeof raw - 1);
    if (n < 0)
        return -1;
    raw[n] = 0;
#endif
    return realpath(raw, out) ? 0 : -1;
}

static int up(char *path)                               /* /a/b/c -> /a/b */
{
    char *slash = strrchr(path, '/');
    if (!slash || slash == path)
        return -1;
    *slash = 0;
    return 0;
}

static int is_ours(const char *module)                  /* "khubin" or something below it, and nothing but a name */
{
    if (strncmp(module, "khubin", 6) != 0 || (module[6] && module[6] != '.'))
        return 0;
    for (const char *c = module; *c; c++)
        if (!((*c >= 'a' && *c <= 'z') || (*c >= '0' && *c <= '9') || *c == '_' || *c == '.'))
            return 0;
    return 1;
}

/* Python's isolated mode is not enough. getpath.py reads PYTHONEXECUTABLE and __PYVENV_LAUNCHER__ all the same and puts them in the
 * place of sys.executable: helpers would then be somebody else's program, and site.py would run the .pth files that lie beside it.
 * OPENSSL_CONF and OPENSSL_MODULES name a library that OpenSSL loads. `open --env` hands such a variable to an app from outside. */
static void clean_environment(void)
{
    extern char **environ;
    static const char *const unwanted[] = {"PYTHON", "__PYVENV_LAUNCHER__", "OPENSSL_", NULL};
    for (int again = 1; again;) {                       /* from the start after each: unsetenv moves the list */
        again = 0;
        for (char **e = environ; e && *e && !again; e++)
            for (const char *const *u = unwanted; *u && !again; u++) {
                const char *end = strchr(*e, '=');
                char name[256];
                if (!end || strncmp(*e, *u, strlen(*u)) != 0 || end - *e >= (long)sizeof name)
                    continue;
                memcpy(name, *e, end - *e);
                name[end - *e] = 0;
                again = unsetenv(name) == 0;
            }
    }
}

static PyStatus add_path(PyConfig *config, const char *contents, const char *below)
{
    char path[PATH_MAX];
    int n = snprintf(path, sizeof path, "%s/%s", contents, below);
    if (n < 0 || n >= (int)sizeof path)
        return PyStatus_Error("the path of the app is too long");
    wchar_t *wide = Py_DecodeLocale(path, NULL);
    if (!wide)
        return PyStatus_NoMemory();
    PyStatus status = PyWideStringList_Append(&config->module_search_paths, wide);
    PyMem_RawFree(wide);
    return status;
}

#define TRY(call) do { status = (call); if (PyStatus_Exception(status)) goto failed; } while (0)

int main(int argc, char **argv)
{
    char exe[PATH_MAX], contents[PATH_MAX], home[PATH_MAX];
    if (own_path(exe) != 0) {
        fprintf(stderr, "Khubin: cannot find its own program file\n");
        return 70;
    }
    strcpy(contents, exe);                              /* .../Khubin.app/Contents/MacOS/Khubin */
    if (up(contents) != 0 || up(contents) != 0)
        return 70;
    if (snprintf(home, sizeof home, "%s/Resources/python", contents) >= (int)sizeof home)
        return 70;

    const char *module = "khubin";
    int first = 1;                                      /* the first word that is for the module */
    if (argc >= 2 && strcmp(argv[1], "-m") == 0) {
        if (argc < 3 || !is_ours(argv[2])) {
            fprintf(stderr, "Khubin: runs nothing but its own parts\n");
            return 64;
        }
        module = argv[2];
        first = 3;
    }

#ifdef __APPLE__
    /* Whoever starts a program lends it their permissions: started in a terminal, Khubin would have those of the terminal and ask for
     * them in its name. So the app is opened by macOS, as with a double click. With KHUBIN_HOME somebody is trying things out. */
    if (first == 1 && getppid() != 1 && !getenv("KHUBIN_HOME") && (argc == 1 || (argc == 2 && (!strcmp(argv[1], "run") || !strcmp(argv[1], "background"))))) {
        up(contents);
        execl("/usr/bin/open", "open", "-n", contents, "--args", argc == 1 ? "run" : argv[1], (char *)NULL);
        return 71;
    }
#endif

    clean_environment();

    /* onnxruntime reports its use to Microsoft unless this is set before it is loaded (on by default since its builds for the Mac
     * and Linux contain the "1DS" library). Khubin promises that nothing leaves the computer but what goes to the AI. */
    setenv("ORT_DISABLE_TELEMETRY", "1", 1);

    PyStatus status;
    PyPreConfig before;
    PyPreConfig_InitIsolatedConfig(&before);
    before.utf8_mode = 1;                               /* started from the Finder there is no LANG: Thai would not go to the log */
    PyConfig config;
    PyConfig_InitIsolatedConfig(&config);               /* no PYTHON... variables, no folder of the person's, not the current one */
    TRY(Py_PreInitialize(&before));

    config.parse_argv = 0;
    config.site_import = 0;                             /* the paths below are all there is; no pyvenv.cfg, no .pth, no sitecustomize */
    config.install_signal_handlers = 1;                 /* Ctrl+C, and no sudden death by SIGPIPE */
    config.configure_c_stdio = 1;
    config.write_bytecode = 0;                          /* a new file inside the app would break its signature */
    config.pathconfig_warnings = 0;
    TRY(PyConfig_SetBytesString(&config, &config.program_name, exe));
    TRY(PyConfig_SetBytesString(&config, &config.executable, exe));
    TRY(PyConfig_SetBytesString(&config, &config.home, home));
    TRY(PyConfig_SetBytesString(&config, &config.run_module, module));
    TRY(PyConfig_SetString(&config, &config.check_hash_pycs_mode, L"never"));

    TRY(add_path(&config, contents, "Resources/app"));
    TRY(add_path(&config, contents, "Resources/python/lib/" PY_LIB));
    TRY(add_path(&config, contents, "Resources/python/lib/" PY_LIB "/lib-dynload"));
    TRY(add_path(&config, contents, "Resources/python/lib/" PY_LIB "/site-packages"));
    config.module_search_paths_set = 1;

    TRY(PyConfig_SetBytesArgv(&config, 1, argv));       /* the name; the module puts its own path in its place */
    for (int i = first; i < argc; i++) {
        wchar_t *word = Py_DecodeLocale(argv[i], NULL);
        if (!word) {
            status = PyStatus_NoMemory();
            goto failed;
        }
        status = PyWideStringList_Append(&config.argv, word);
        PyMem_RawFree(word);
        if (PyStatus_Exception(status))
            goto failed;
    }
    TRY(Py_InitializeFromConfig(&config));
    PyConfig_Clear(&config);
    return Py_RunMain();

failed:
    PyConfig_Clear(&config);
    Py_ExitStatusException(status);
}
