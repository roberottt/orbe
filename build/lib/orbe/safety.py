"""Controles del usuario: confirmación de acciones y botón de emergencia.

- confirm: decide qué acciones necesitan tu permiso. Pregunta con un diálogo nativo de macOS y
  después devuelve el foco a la app en la que estaba trabajando el agente, para que lo siguiente
  que escriba no acabe en el diálogo ni en el terminal.
- KillSwitch: lleva el ratón a la esquina superior izquierda de la pantalla y el agente se para
  antes de su siguiente acción (como el "failsafe" de pyautogui). Ctrl+C en el terminal también.
"""

from __future__ import annotations

import json
import os
import subprocess

from AppKit import NSApplicationActivateIgnoringOtherApps, NSWorkspace

from anthropic.tools.computer import BetaComputerConfirmContext

from . import mac_input

from .i18n import tr

KEYBOARD = {"type", "key", "hold_key"}
CLICKS = {"left_click", "right_click", "middle_click", "double_click", "triple_click",
          "left_click_drag", "left_mouse_down", "left_mouse_up"}
# Sin efecto en el escritorio: nunca se pregunta por ellas.
PASSIVE = {"screenshot", "zoom", "cursor_position", "wait", "mouse_move", "scroll"}

# Combinaciones que siempre se preguntan, aunque el modo sea "auto".
RISKY_COMBOS = {"cmd+q", "cmd+w", "cmd+delete", "cmd+backspace", "cmd+shift+delete",
                "cmd+shift+backspace", "cmd+alt+escape", "ctrl+cmd+q"}


class Aborted(Exception):
    """El usuario ha pedido parar."""


def _shown(value: object) -> str:
    # Escapa lo que no sea ASCII imprimible: el texto puede venir de la pantalla.
    return json.dumps(value, ensure_ascii=True, indent=1)[:600]


def ask_user(question: str) -> bool:
    """Diálogo nativo. Devuelve el foco a la app de antes al cerrarse."""
    previous = NSWorkspace.sharedWorkspace().frontmostApplication()
    script = [
        "on run argv",
        'set r to display dialog (item 1 of argv) with title "Orbe" '
        "buttons {item 2 of argv, item 3 of argv} default button (item 3 of argv) "
        "cancel button (item 2 of argv) with icon caution giving up after 60",
        'if gave up of r then return "no"',
        'return "yes"',
        "end run",
    ]
    cmd = ["osascript"]
    for line in script:
        cmd += ["-e", line]
    cmd += ["--", question, tr("Denegar"), tr("Permitir")]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=70).stdout.strip()
    except subprocess.TimeoutExpired:
        out = "no"
    finally:
        if previous is not None:
            previous.activateWithOptions_(NSApplicationActivateIgnoringOtherApps)
    return out == "yes"


def _combo_key(text: str):
    """Normaliza un atajo igual que lo ejecuta mac_input: (modificadores, código de tecla).
    Así «cmd+ Q», «command+q» o «super+q» cuentan como el mismo cmd+q."""
    try:
        mods, key = mac_input.parse_combo(text)
        code = mac_input._keycode(key) if key else None
    except Exception:
        return None  # el ejecutor también la rechazará
    return (frozenset(mods), code)


_RISKY_NORMALIZED = {_combo_key(c) for c in RISKY_COMBOS}


def make_confirm(mode: str):
    """mode: 'auto' (solo combinaciones peligrosas), 'keyboard' (por defecto: todo lo que
    escribe) o 'all' (también los clics)."""
    ask_for = {"auto": set(), "keyboard": KEYBOARD, "all": KEYBOARD | CLICKS}[mode]

    def confirm(context: BetaComputerConfirmContext) -> bool:
        member = context.member
        if member in PASSIVE:
            return True
        data = context.input.to_dict()
        risky = member in ("key", "hold_key") and _combo_key(str(data.get("text", ""))) in _RISKY_NORMALIZED
        if member not in ask_for and not risky:
            return True
        return ask_user(tr("El agente quiere usar «{member}» con:\n{data}\n\n¿Lo permites?", member=member, data=_shown(data)))

    return confirm


class KillSwitch:
    CORNER_PT = 4

    def __init__(self) -> None:
        self.triggered = False

    def check(self) -> None:
        if self.triggered:
            raise Aborted(tr("Parado por el usuario"))
        stop_file = os.environ.get("ORBE_STOP_FILE")
        if stop_file and os.path.exists(stop_file):
            try:
                os.unlink(stop_file)
            except OSError:
                pass
            raise Aborted(tr("Parado por el usuario (botón de parar)"))
        x, y = mac_input.cursor()
        if x <= self.CORNER_PT and y <= self.CORNER_PT:
            self.triggered = True
            raise Aborted(tr("Parado: el ratón está en la esquina superior izquierda"))
