"""Árbol de Accesibilidad de macOS: la vía rápida.

En vez de que Claude adivine píxeles en una captura, le damos la lista de elementos de la app
activa (botones, campos, menús, enlaces) con su posición. Puede pulsar uno por id con AXPress,
sin depender de la visión. Es más rápido, más preciso y gasta menos tokens que una captura.
"""

from __future__ import annotations

from dataclasses import dataclass

import ApplicationServices as AX
from AppKit import NSWorkspace

INTERACTIVE = {
    "AXButton", "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXMenuButton", "AXMenuItem",
    "AXMenuBarItem", "AXTextField", "AXTextArea", "AXSearchField", "AXComboBox", "AXLink",
    "AXSlider", "AXIncrementor", "AXDisclosureTriangle", "AXTab", "AXCell", "AXRow",
    "AXSwitch", "AXSegmentedControl", "AXColorWell", "AXDateField",
}
TEXTUAL = {"AXStaticText", "AXHeading", "AXImage"}


@dataclass
class Element:
    ref: object
    role: str
    label: str
    center_pt: tuple[float, float]
    actions: list[str]


def is_trusted() -> bool:
    return bool(AX.AXIsProcessTrusted())


def _attr(elem, name):
    err, value = AX.AXUIElementCopyAttributeValue(elem, name, None)
    return value if err == 0 else None


def _point(value):
    ok, pt = AX.AXValueGetValue(value, AX.kAXValueCGPointType, None)
    return pt if ok else None


def _size(value):
    ok, sz = AX.AXValueGetValue(value, AX.kAXValueCGSizeType, None)
    return sz if ok else None


def _label(elem) -> str:
    for name in ("AXTitle", "AXDescription", "AXValue", "AXPlaceholderValue", "AXHelp"):
        v = _attr(elem, name)
        if isinstance(v, str) and v.strip():
            return " ".join(v.split())[:80]
    return ""


def _actions(elem) -> list[str]:
    err, names = AX.AXUIElementCopyActionNames(elem, None)
    return list(names) if err == 0 and names else []


def frontmost_app():
    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    return app.localizedName(), app.processIdentifier()


class AccessibilityTree:
    def __init__(self, max_elements: int = 250, max_depth: int = 30) -> None:
        self.max_elements = max_elements
        self.max_depth = max_depth
        self.last: list[Element] = []

    def snapshot(self, screen_w_pt: int, screen_h_pt: int) -> tuple[str, list[Element]]:
        name, pid = frontmost_app()
        app = AX.AXUIElementCreateApplication(pid)
        AX.AXUIElementSetMessagingTimeout(app, 1.0)
        # Chrome y las apps Electron solo exponen su contenido web si se lo pedimos.
        AX.AXUIElementSetAttributeValue(app, "AXManualAccessibility", True)

        found: list[Element] = []
        roots = []
        for attr in ("AXFocusedWindow", "AXMenuBar"):
            v = _attr(app, attr)
            if v is not None:
                roots.append(v)
        stack = [(r, 0) for r in reversed(roots)]
        visited = 0
        while stack and len(found) < self.max_elements and visited < 5000:
            elem, depth = stack.pop()
            visited += 1
            role = _attr(elem, "AXRole") or ""
            pos, size = _attr(elem, "AXPosition"), _attr(elem, "AXSize")
            p = _point(pos) if pos is not None else None
            s = _size(size) if size is not None else None
            on_screen = (
                p is not None and s is not None and s.width > 1 and s.height > 1
                and 0 <= p.x + s.width / 2 < screen_w_pt and 0 <= p.y + s.height / 2 < screen_h_pt
            )
            if role in INTERACTIVE or role in TEXTUAL:
                label = _label(elem)
                keep = on_screen and (role in INTERACTIVE or label)
                # Los menús de la barra solo interesan cerrados (su nombre); no bajamos dentro.
                if keep:
                    found.append(Element(elem, role, label,
                                         (p.x + s.width / 2, p.y + s.height / 2), _actions(elem)))
            if depth >= self.max_depth or role in ("AXMenuBarItem",):
                continue
            children = _attr(elem, "AXChildren") or []
            for child in reversed(list(children)):
                stack.append((child, depth + 1))
        self.last = found
        return name, found

    def press(self, index: int) -> str:
        if not (0 <= index < len(self.last)):
            raise IndexError("id fuera de rango: vuelve a llamar a ui_elements")
        el = self.last[index]
        action = "AXPress" if "AXPress" in el.actions else ("AXShowMenu" if "AXShowMenu" in el.actions else None)
        if action is None:
            raise ValueError(f"El elemento [{index}] no admite AXPress; usa un clic en su coordenada")
        err = AX.AXUIElementPerformAction(el.ref, action)
        if err != 0:
            raise RuntimeError(f"AXPress falló con código {err}; usa un clic en su coordenada")
        return f"{action} sobre [{index}] {el.role} {el.label!r}"
