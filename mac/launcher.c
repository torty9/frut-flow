// The executable of the downloadable frutflow.app: runs Resources/app/flow.py with
// the Python in Resources/python, inside this very process. macOS then sees one
// ordinary app, so its permissions, menu-bar icon and login item just work. (A
// script that exec's python3 loses its menu-bar icon on macOS 27; see the top of
// flow.py.) Built by mac/build-dmg.sh.
#include <Python.h>
#include <fcntl.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <sys/stat.h>
#include <unistd.h>

#define MAX_LOG_BYTES (5 * 1024 * 1024)

// Opened as an app there is no terminal: send output to ~/.flowdictate/flow.log,
// owner-only, with the previous 5 MB kept as flow.log.1.
static void log_to_file(const char *home) {
    char dir[PATH_MAX], log[PATH_MAX], old[PATH_MAX];
    snprintf(dir, sizeof dir, "%s/.flowdictate", home);
    snprintf(log, sizeof log, "%s/flow.log", dir);
    snprintf(old, sizeof old, "%s/flow.log.1", dir);
    mkdir(dir, 0700);
    struct stat st;
    if (stat(log, &st) == 0 && st.st_size >= MAX_LOG_BYTES) rename(log, old);
    int fd = open(log, O_WRONLY | O_CREAT | O_APPEND, 0600);
    if (fd < 0) return;
    dup2(fd, STDOUT_FILENO);
    dup2(fd, STDERR_FILENO);
    if (fd > STDERR_FILENO) close(fd);
}

int main(int argc, char **argv) {
    char raw[PATH_MAX], exe[PATH_MAX];
    uint32_t size = sizeof raw;
    if (_NSGetExecutablePath(raw, &size) != 0 || !realpath(raw, exe)) return 1;
    for (int up = 0; up < 2; up++) {              // …/Contents/MacOS/frutflow -> …/Contents
        char *slash = strrchr(exe, '/');
        if (!slash) return 1;
        *slash = '\0';
    }
    char home[PATH_MAX + 64], python[PATH_MAX + 64], script[PATH_MAX + 64];
    snprintf(home, sizeof home, "%s/Resources/python", exe);
    snprintf(python, sizeof python, "%s/bin/python3", home);
    snprintf(script, sizeof script, "%s/Resources/app/flow.py", exe);

    // Nothing may write into the bundle: that would break its signature.
    setenv("PYTHONDONTWRITEBYTECODE", "1", 1);    // for the helpers flow.py starts
    const char *user = getenv("HOME");
    if (user) {
        char cache[PATH_MAX];
        snprintf(cache, sizeof cache, "%s/Library/Caches/frutflow/numba", user);
        setenv("NUMBA_CACHE_DIR", cache, 1);
        if (argc == 1) log_to_file(user);         // with arguments it's a command: print
    }

    PyPreConfig pre;
    PyPreConfig_InitPythonConfig(&pre);
    pre.use_environment = 0;
    pre.utf8_mode = 1;                            // Finder starts apps without a locale
    PyStatus status = Py_PreInitialize(&pre);
    if (PyStatus_Exception(status)) Py_ExitStatusException(status);

    PyConfig config;
    PyConfig_InitPythonConfig(&config);
    config.use_environment = 0;                   // the user's PYTHONPATH isn't ours
    config.user_site_directory = 0;
    config.write_bytecode = 0;
    config.parse_argv = 0;
    argv[0] = script;                             // sys.argv as `python3 flow.py …` has it
#define CHECK(call) do { status = (call); if (PyStatus_Exception(status)) goto fail; } while (0)
    CHECK(PyConfig_SetBytesArgv(&config, argc, argv));
    CHECK(PyConfig_SetBytesString(&config, &config.home, home));
    CHECK(PyConfig_SetBytesString(&config, &config.executable, python));
    CHECK(PyConfig_SetBytesString(&config, &config.run_filename, script));
    CHECK(Py_InitializeFromConfig(&config));
    PyConfig_Clear(&config);
    return Py_RunMain();
fail:
    PyConfig_Clear(&config);
    Py_ExitStatusException(status);
}
