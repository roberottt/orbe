// Lanzador nativo de Orbe.app: arranca la app de Python como proceso hijo.
// Al ser hijo de Orbe.app, macOS atribuye a Orbe los permisos de Accesibilidad,
// Grabación de pantalla y Micrófono (y no a la terminal).
#include <mach-o/dyld.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

#ifndef ORBE_PYTHON
#error "Compila con -DORBE_PYTHON=\"/ruta/.venv/bin/python\""
#endif
#ifndef ORBE_ROOT
#error "Compila con -DORBE_ROOT=\"/ruta/del/proyecto\""
#endif

extern char **environ;
static pid_t child = 0;

static void forward(int sig) {
    if (child > 0) kill(child, sig);
}

int main(int argc, char *argv[]) {
    char exe[4096];
    uint32_t size = sizeof(exe);
    if (_NSGetExecutablePath(exe, &size) == 0) setenv("ORBE_APP_EXECUTABLE", exe, 1);
    setenv("PYTHONDONTWRITEBYTECODE", "1", 0);
    chdir(ORBE_ROOT);

    char *args[] = {ORBE_PYTHON, "-m", "orbe.app", NULL};
    if (posix_spawn(&child, ORBE_PYTHON, NULL, NULL, args, environ) != 0) {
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
