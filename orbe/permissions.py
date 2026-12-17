"""Los permisos de macOS que necesita Orbe: comprobarlos, pedirlos y reiniciar la app."""

from __future__ import annotations

import os
import subprocess
import sys

import Quartz
from AppKit import NSWorkspace
from Foundation import NSURL

from .i18n import tr

# (clave, nombre, para qué, ¿imprescindible?)
PERMISSIONS = [
    ("accessibility", "Accesibilidad", "Para hacer clic, escribir y leer los botones de las apps.", True),
    ("screen", "Grabación de pantalla", "Para ver lo que hay en la pantalla.", True),
    ("microphone", "Micrófono", "Para darle órdenes con la voz.", False),
]
PANES = {"accessibility": "Privacy_Accessibility", "screen": "Privacy_ScreenCapture",
         "microphone": "Privacy_Microphone"}


def status() -> dict[str, str]:
    """ok | missing | ask (sin pedir todavía) | unknown"""
    import ApplicationServices as AX
    result = {"accessibility": "ok" if AX.AXIsProcessTrusted() else "missing",
              "screen": "ok" if Quartz.CGPreflightScreenCaptureAccess() else "missing"}
    try:
        from AVFoundation import AVCaptureDevice, AVMediaTypeAudio
        mic = AVCaptureDevice.authorizationStatusForMediaType_(AVMediaTypeAudio)
        result["microphone"] = {3: "ok", 0: "ask"}.get(mic, "missing")
    except ImportError:
        result["microphone"] = "unknown"
    # Solo para capturas de la interfaz: ORBE_PREVIEW_PERMS="screen=missing,microphone=ask"
    if os.environ.get("ORBE_PREVIEW") == "1" and os.environ.get("ORBE_PREVIEW_PERMS"):
        result.update(dict(item.split("=") for item in os.environ["ORBE_PREVIEW_PERMS"].split(",")))
    return result


def all_required_granted() -> bool:
    s = status()
    return all(s[key] == "ok" for key, _, _, required in PERMISSIONS if required)


def open_pane(key: str) -> None:
    NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(
        f"x-apple.systempreferences:com.apple.preference.security?{PANES[key]}"))


def request(key: str) -> None:
    """Muestra el aviso del sistema la primera vez; si ya se pidió, abre la sección de Ajustes."""
    if key == "accessibility":
        import ApplicationServices as AX
        AX.AXIsProcessTrustedWithOptions({AX.kAXTrustedCheckOptionPrompt: True})
        open_pane(key)
    elif key == "screen":
        # Solo la primera vez muestra un aviso; después, macOS ya no pregunta: hay que ir a Ajustes.
        if not Quartz.CGRequestScreenCaptureAccess():
            open_pane(key)
    elif key == "microphone":
        from AVFoundation import AVCaptureDevice, AVMediaTypeAudio
        if AVCaptureDevice.authorizationStatusForMediaType_(AVMediaTypeAudio) == 0:
            AVCaptureDevice.requestAccessForMediaType_completionHandler_(AVMediaTypeAudio, lambda ok: None)
        else:
            open_pane(key)


def relaunch(quit_app) -> None:
    """Cierra Orbe y la vuelve a abrir (macOS aplica la Grabación de pantalla al reiniciar)."""
    exe = os.environ.get("ORBE_APP_EXECUTABLE", "")
    if ".app/" in exe:
        argv = ["/usr/bin/open", "-n", exe[: exe.index(".app/") + 4]]
    else:  # desde la terminal
        argv = [sys.executable, "-m", "orbe.app", *sys.argv[1:]]
    # Un proceso aparte espera a que esta app se cierre y la vuelve a abrir. Sin shell: la lista
    # de argumentos va tal cual, sin interpretar comillas ni rutas.
    waiter = "import subprocess, sys, time; time.sleep(1); subprocess.Popen(sys.argv[1:])"
    subprocess.Popen([sys.executable, "-c", waiter, *argv], start_new_session=True, cwd=os.getcwd(),
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    quit_app()
