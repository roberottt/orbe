// Lanzador nativo de Orbe.app: arranca la app de Python como proceso hijo.
// Al ser hijo de Orbe.app, macOS atribuye a Orbe los permisos de Accesibilidad,
// Grabación de pantalla y Micrófono (y no a la terminal).
//
// Dos modos de compilación:
//   -DORBE_BUNDLED                          release: Python va dentro de la app
//                                           (Contents/Resources/python)
//   -DORBE_PYTHON="..." -DORBE_ROOT="..."   desarrollo: usa el .venv del proyecto
#include <limits.h>
#include <mach-o/dyld.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;
static pid_t child = 0;

static void forward(int sig) {
    if (child > 0) kill(child, sig);
}

int main(int argc, char *argv[]) {
    char exe[PATH_MAX], real[PATH_MAX];
    uint32_t size = sizeof(exe);
    if (_NSGetExecutablePath(exe, &size) != 0 || realpath(exe, real) == NULL) {
        fprintf(stderr, "Orbe: no encuentro el ejecutable\n");
        return 1;
    }
    setenv("ORBE_APP_EXECUTABLE", real, 1);
    setenv("PYTHONDONTWRITEBYTECODE", "1", 0);

#ifdef ORBE_BUNDLED
    // .../Orbe.app/Contents/MacOS/Orbe -> .../Orbe.app/Contents/Resources
    char contents[PATH_MAX], python[PATH_MAX], resources[PATH_MAX];
    strncpy(contents, real, sizeof(contents) - 1);
    contents[sizeof(contents) - 1] = 0;
    for (int up = 0; up < 2; up++) {  // quita «/Orbe» y luego «/MacOS»
        char *slash = strrchr(contents, '/');
        if (slash == NULL) return 1;
        *slash = 0;
    }
    snprintf(resources, sizeof(resources), "%s/Resources", contents);
    snprintf(python, sizeof(python), "%s/python/bin/python3", resources);
    unsetenv("PYTHONHOME");
    unsetenv("PYTHONPATH");
    setenv("PYTHONNOUSERSITE", "1", 1);
    chdir(resources);
#else
#if !defined(ORBE_PYTHON) || !defined(ORBE_ROOT)
#error "Compila con -DORBE_BUNDLED, o con -DORBE_PYTHON=... y -DORBE_ROOT=..."
#endif
    const char *python = ORBE_PYTHON;
    chdir(ORBE_ROOT);
#endif

    char *args[] = {(char *)python, "-m", "orbe.app", NULL};
    if (posix_spawn(&child, python, NULL, NULL, args, environ) != 0) {
        perror("Orbe: no puedo arrancar Python");
        return 1;
    }
    signal(SIGTERM, forward);
    signal(SIGINT, forward);
    signal(SIGHUP, forward);
    int status = 0;
    while (waitpid(child, &status, 0) < 0) {}
    return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
}
