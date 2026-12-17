"""Ratón y teclado con eventos Quartz (CGEvent): rápido y sin dependencias extra.

Necesita el permiso de Accesibilidad para el terminal (o la app) que ejecuta el agente.
Las coordenadas que recibe están en *puntos* de pantalla.
"""

from __future__ import annotations

import time

import Quartz

from anthropic.tools import ToolError

# Códigos de tecla virtuales de macOS (distribución ANSI/US para las letras).
KEYCODES: dict[str, int] = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
    "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19,
    "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27, "8": 28,
    "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "l": 37, "j": 38,
    "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47,
    "`": 50,
    "return": 36, "enter": 36, "kpenter": 76, "tab": 48, "space": 49, "backspace": 51,
    "escape": 53, "esc": 53, "delete": 117, "forwarddelete": 117,
    "home": 115, "end": 119, "pageup": 116, "pagedown": 121, "prior": 116, "next": 121,
    "left": 123, "right": 124, "down": 125, "up": 126,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100,
    "f9": 101, "f10": 109, "f11": 103, "f12": 111,
}
# xdotool llama "BackSpace" a la tecla de borrar hacia atrás; en Mac es la tecla "delete".
ALIASES = {"minus": "-", "equal": "=", "comma": ",", "period": ".", "slash": "/",
           "semicolon": ";", "apostrophe": "'", "grave": "`", "bracketleft": "[",
           "bracketright": "]", "backslash": "\\", "plus": "="}

MODIFIERS: dict[str, tuple[int, int]] = {
    # nombre -> (keycode, flag)
    "cmd": (55, Quartz.kCGEventFlagMaskCommand),
    "shift": (56, Quartz.kCGEventFlagMaskShift),
    "alt": (58, Quartz.kCGEventFlagMaskAlternate),
    "ctrl": (59, Quartz.kCGEventFlagMaskControl),
    "fn": (63, Quartz.kCGEventFlagMaskSecondaryFn),
}
MOD_ALIASES = {"command": "cmd", "super": "cmd", "meta": "cmd", "win": "cmd", "cmd_l": "cmd",
               "super_l": "cmd", "option": "alt", "opt": "alt", "alt_l": "alt",
               "control": "ctrl", "ctrl_l": "ctrl", "control_l": "ctrl", "shift_l": "shift"}


def _norm(name: str) -> str:
    """'Page_Up' -> 'pageup', 'KP_Enter' -> 'kpenter'."""
    return name.strip().lower().replace("_", "")


def parse_combo(combo: str) -> tuple[list[str], str | None]:
    """'ctrl+shift+t' -> (['ctrl', 'shift'], 't'). Una combinación sin tecla final es válida
    (p. ej. 'shift' para hold_key)."""
    parts = [p for p in combo.split("+") if p != ""] if combo != "+" else ["+"]
    mods: list[str] = []
    key: str | None = None
    for raw in parts:
        low = raw.strip().lower()
        mod = MOD_ALIASES.get(low, low)
        if mod in MODIFIERS:
            mods.append(mod)
            continue
        if key is not None:
            raise ToolError(f"Combinación no válida: {combo!r}")
        key = raw.strip() or raw  # « q» es q; un espacio solo es la tecla espacio
    return mods, key


def _keycode(key: str) -> int:
    k = key if len(key) == 1 else _norm(key)
    k = ALIASES.get(k, k).lower()
    if k not in KEYCODES:
        raise ToolError(f"Tecla desconocida: {key!r}")
    return KEYCODES[k]


def _post(event) -> None:
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


def _flags(mods: list[str]) -> int:
    f = 0
    for m in mods:
        f |= MODIFIERS[m][1]
    return f


# ---- ratón ----------------------------------------------------------------------------

_BUTTONS = {
    "left": (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp, Quartz.kCGMouseButtonLeft,
             Quartz.kCGEventLeftMouseDragged),
    "right": (Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp, Quartz.kCGMouseButtonRight,
              Quartz.kCGEventRightMouseDragged),
    "middle": (Quartz.kCGEventOtherMouseDown, Quartz.kCGEventOtherMouseUp, Quartz.kCGMouseButtonCenter,
               Quartz.kCGEventOtherMouseDragged),
}


def cursor() -> tuple[float, float]:
    loc = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
    return loc.x, loc.y


def move(x: float, y: float) -> None:
    ev = Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventMouseMoved, (x, y), Quartz.kCGMouseButtonLeft)
    _post(ev)


def click(x: float | None, y: float | None, button: str = "left", count: int = 1,
          mods: list[str] | None = None, restore: bool = False) -> None:
    """Clic en (x, y). Con restore=True, el puntero vuelve a donde estaba: el agente "tiene su
    propio cursor" y el tuyo no salta por la pantalla."""
    original = cursor()
    if x is None or y is None:
        x, y = original
        restore = False
    else:
        move(x, y)
        time.sleep(0.02)
    down_t, up_t, btn, _ = _BUTTONS[button]
    flags = _flags(mods or [])
    for i in range(1, count + 1):
        for etype in (down_t, up_t):
            ev = Quartz.CGEventCreateMouseEvent(None, etype, (x, y), btn)
            Quartz.CGEventSetIntegerValueField(ev, Quartz.kCGMouseEventClickState, i)
            if flags:
                Quartz.CGEventSetFlags(ev, flags)
            _post(ev)
        time.sleep(0.01)
    if restore:
        time.sleep(0.03)
        Quartz.CGWarpMouseCursorPosition(original)
        # Tras un warp, macOS congela el ratón ~0,25 s; esto lo evita.
        Quartz.CGAssociateMouseAndMouseCursorPosition(True)


def mouse_down(x: float, y: float) -> None:
    ev = Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventLeftMouseDown, (x, y), Quartz.kCGMouseButtonLeft)
    _post(ev)


def mouse_up(x: float, y: float) -> None:
    ev = Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventLeftMouseUp, (x, y), Quartz.kCGMouseButtonLeft)
    _post(ev)


def drag(x0: float, y0: float, x1: float, y1: float, mods: list[str] | None = None, steps: int = 20) -> None:
    flags = _flags(mods or [])
    move(x0, y0)
    time.sleep(0.03)
    down = Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventLeftMouseDown, (x0, y0), Quartz.kCGMouseButtonLeft)
    if flags:
        Quartz.CGEventSetFlags(down, flags)
    _post(down)
    for i in range(1, steps + 1):
        x = x0 + (x1 - x0) * i / steps
        y = y0 + (y1 - y0) * i / steps
        ev = Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventLeftMouseDragged, (x, y), Quartz.kCGMouseButtonLeft)
        if flags:
            Quartz.CGEventSetFlags(ev, flags)
        _post(ev)
        time.sleep(0.01)
    up = Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventLeftMouseUp, (x1, y1), Quartz.kCGMouseButtonLeft)
    if flags:
        Quartz.CGEventSetFlags(up, flags)
    _post(up)


def scroll(direction: str, amount: int, mods: list[str] | None = None) -> None:
    dy = {"up": amount, "down": -amount}.get(direction, 0)
    dx = {"left": amount, "right": -amount}.get(direction, 0)
    ev = Quartz.CGEventCreateScrollWheelEvent(None, Quartz.kCGScrollEventUnitLine, 2, dy, dx)
    flags = _flags(mods or [])
    if flags:
        Quartz.CGEventSetFlags(ev, flags)
    _post(ev)


# ---- teclado --------------------------------------------------------------------------

def _key_event(code: int, down: bool, flags: int) -> None:
    ev = Quartz.CGEventCreateKeyboardEvent(None, code, down)
    Quartz.CGEventSetFlags(ev, flags)
    _post(ev)


def press_combo(combo: str, repeat: int = 1) -> None:
    mods, key = parse_combo(combo)
    if key is None and not mods:
        raise ToolError("Combinación vacía")
    code = _keycode(key) if key is not None else None
    flags = _flags(mods)
    for _ in range(repeat):
        held = 0
        for m in mods:  # pulsamos los modificadores de verdad: cmd+tab y similares lo necesitan
            held |= MODIFIERS[m][1]
            _key_event(MODIFIERS[m][0], True, held)
        if code is not None:
            _key_event(code, True, flags)
            _key_event(code, False, flags)
        for m in reversed(mods):
            held &= ~MODIFIERS[m][1]
            _key_event(MODIFIERS[m][0], False, held)
        time.sleep(0.02)


def hold_combo(combo: str, seconds: float) -> None:
    mods, key = parse_combo(combo)
    code = _keycode(key) if key is not None else None
    flags = _flags(mods)
    held = 0
    for m in mods:
        held |= MODIFIERS[m][1]
        _key_event(MODIFIERS[m][0], True, held)
    if code is not None:
        _key_event(code, True, flags)
    try:
        time.sleep(seconds)
    finally:
        if code is not None:
            _key_event(code, False, flags)
        for m in reversed(mods):
            held &= ~MODIFIERS[m][1]
            _key_event(MODIFIERS[m][0], False, held)


def type_text(text: str) -> None:
    """Escribe texto Unicode (tildes, ñ, emojis) sin depender de la distribución del teclado."""
    for line_i, line in enumerate(text.split("\n")):
        if line_i > 0:
            press_combo("Return")
        for i in range(0, len(line), 16):
            chunk = line[i:i + 16]
            for down in (True, False):
                ev = Quartz.CGEventCreateKeyboardEvent(None, 0, down)
                Quartz.CGEventSetFlags(ev, 0)
                Quartz.CGEventKeyboardSetUnicodeString(ev, len(chunk.encode("utf-16-le")) // 2, chunk)
                _post(ev)
            time.sleep(0.008)
