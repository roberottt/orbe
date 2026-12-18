"""Driver de escritorio para `computer_toolset_20260801`: implementa las 17 herramientas
sobre el Mac real, más dos herramientas propias basadas en Accesibilidad."""

from __future__ import annotations

import time

from anthropic import beta_tool
from anthropic.tools import ToolError
from anthropic.tools.computer import (
    BetaAbstractComputerToolset20260801,
    BetaComputerCursorPositionResult,
    BetaScreenshotResult,
    BetaToolsetCallContext,
)
from anthropic.types.beta import (
    BetaComputerCursorPositionInput,
    BetaComputerDoubleClickInput,
    BetaComputerHoldKeyInput,
    BetaComputerKeyInput,
    BetaComputerLeftClickDragInput,
    BetaComputerLeftClickInput,
    BetaComputerLeftMouseDownInput,
    BetaComputerLeftMouseUpInput,
    BetaComputerMiddleClickInput,
    BetaComputerMouseMoveInput,
    BetaComputerRightClickInput,
    BetaComputerScreenshotInput,
    BetaComputerScrollInput,
    BetaComputerTripleClickInput,
    BetaComputerTypeInput,
    BetaComputerWaitInput,
    BetaComputerZoomInput,
)

from . import mac_input as mi
from .ax import AccessibilityTree
from .safety import Aborted, KillSwitch
from .screen import Screen

MAX_WAIT_S = 10
MAX_HOLD_S = 5
MAX_REPEAT = 30
MAX_SCROLL = 30
MAX_TYPE_CHARS = 5000
SETTLE_S = 0.15  # deja que la interfaz reaccione antes de la siguiente captura


def _mods(text: str | None) -> list[str]:
    if not text:
        return []
    mods, key = mi.parse_combo(text)
    if key is not None:
        raise ToolError(f"text debe ser solo modificadores (shift, ctrl, alt, super), no {text!r}")
    return mods


class MacDesktop(BetaAbstractComputerToolset20260801):
    def __init__(self, screen: Screen, kill: KillSwitch, log=print, **options) -> None:
        super().__init__(**options)
        self.screen = screen
        self.kill = kill
        self.log = log

    # Cada acción pasa por aquí: comprobamos el botón de emergencia y registramos el tiempo.
    def execute(self, context, name, input):
        try:
            self.kill.check()
        except Aborted as exc:
            raise ToolError(str(exc)) from exc
        started = time.monotonic()
        result = super().execute(context, name, input)
        self.log(f"   · {name} ({(time.monotonic() - started) * 1000:.0f} ms)")
        return result

    # ---- ver ---------------------------------------------------------------------------

    def screenshot(self, context: BetaToolsetCallContext, input: BetaComputerScreenshotInput) -> BetaScreenshotResult:
        return BetaScreenshotResult(data=self.screen.screenshot_b64(), media_type="image/jpeg")

    def zoom(self, context: BetaToolsetCallContext, input: BetaComputerZoomInput) -> BetaScreenshotResult:
        return BetaScreenshotResult(data=self.screen.zoom_b64(input.region), media_type="image/jpeg")

    def cursor_position(self, context: BetaToolsetCallContext, input: BetaComputerCursorPositionInput) -> BetaComputerCursorPositionResult:
        x, y = self.screen.to_shot(*mi.cursor())
        return BetaComputerCursorPositionResult(x=x, y=y)

    # ---- ratón -------------------------------------------------------------------------

    def _click(self, coordinate, text, button="left", count=1) -> None:
        x, y = self.screen.to_points(coordinate) if coordinate else (None, None)
        mi.click(x, y, button=button, count=count, mods=_mods(text))
        time.sleep(SETTLE_S)

    def left_click(self, context: BetaToolsetCallContext, input: BetaComputerLeftClickInput) -> None:
        self._click(input.coordinate, input.text)

    def right_click(self, context: BetaToolsetCallContext, input: BetaComputerRightClickInput) -> None:
        self._click(input.coordinate, input.text, button="right")

    def middle_click(self, context: BetaToolsetCallContext, input: BetaComputerMiddleClickInput) -> None:
        self._click(input.coordinate, input.text, button="middle")

    def double_click(self, context: BetaToolsetCallContext, input: BetaComputerDoubleClickInput) -> None:
        self._click(input.coordinate, input.text, count=2)

    def triple_click(self, context: BetaToolsetCallContext, input: BetaComputerTripleClickInput) -> None:
        self._click(input.coordinate, input.text, count=3)

    def left_click_drag(self, context: BetaToolsetCallContext, input: BetaComputerLeftClickDragInput) -> None:
        x0, y0 = self.screen.to_points(input.start_coordinate)
        x1, y1 = self.screen.to_points(input.coordinate)
        mi.drag(x0, y0, x1, y1, mods=_mods(input.text))
        time.sleep(SETTLE_S)

    def mouse_move(self, context: BetaToolsetCallContext, input: BetaComputerMouseMoveInput) -> None:
        mi.move(*self.screen.to_points(input.coordinate))

    def left_mouse_down(self, context: BetaToolsetCallContext, input: BetaComputerLeftMouseDownInput) -> None:
        mi.mouse_down(*mi.cursor())

    def left_mouse_up(self, context: BetaToolsetCallContext, input: BetaComputerLeftMouseUpInput) -> None:
        mi.mouse_up(*mi.cursor())

    def scroll(self, context: BetaToolsetCallContext, input: BetaComputerScrollInput) -> None:
        if not (1 <= input.scroll_amount <= MAX_SCROLL):
            raise ToolError(f"scroll_amount debe estar entre 1 y {MAX_SCROLL}")
        if input.coordinate:
            mi.move(*self.screen.to_points(input.coordinate))
            time.sleep(0.02)
        mi.scroll(input.scroll_direction, input.scroll_amount, mods=_mods(input.text))
        time.sleep(SETTLE_S)

    # ---- teclado -----------------------------------------------------------------------

    def type(self, context: BetaToolsetCallContext, input: BetaComputerTypeInput) -> None:
        if len(input.text) > MAX_TYPE_CHARS:
            raise ToolError(f"Texto demasiado largo (máx. {MAX_TYPE_CHARS} caracteres por llamada)")
        mi.type_text(input.text)
        time.sleep(SETTLE_S)

    def key(self, context: BetaToolsetCallContext, input: BetaComputerKeyInput) -> None:
        repeat = input.repeat or 1
        if not (1 <= repeat <= MAX_REPEAT):
            raise ToolError(f"repeat debe estar entre 1 y {MAX_REPEAT}")
        mi.press_combo(input.text, repeat)
        time.sleep(SETTLE_S)

    def hold_key(self, context: BetaToolsetCallContext, input: BetaComputerHoldKeyInput) -> None:
        if not (0 < input.duration <= MAX_HOLD_S):
            raise ToolError(f"duration debe estar entre 1 y {MAX_HOLD_S} s")
        mi.hold_combo(input.text, input.duration)

    def wait(self, context: BetaToolsetCallContext, input: BetaComputerWaitInput) -> None:
        if not (0 <= input.duration <= MAX_WAIT_S):
            raise ToolError(f"duration debe estar entre 0 y {MAX_WAIT_S} s")
        time.sleep(input.duration)


def make_ax_tools(screen: Screen, tree: AccessibilityTree, kill: KillSwitch, confirm_press=None):
    """Herramientas propias: leer los elementos de la app activa y pulsarlos por id.
    confirm_press(descripción) -> bool, si los clics necesitan permiso."""

    @beta_tool
    def ui_elements() -> str:
        """List the interactive elements (buttons, fields, menus, links, cells, labels) of the
        frontmost macOS app, read from the Accessibility API. Each line is
        `[id] Role "label" @ (x, y)`, where (x, y) is the element's center in screenshot pixels,
        valid for clicks. Faster and more precise than reading a screenshot: call it first when
        you need to find something in a native app or a browser."""
        try:
            kill.check()
        except Aborted as exc:
            raise ToolError(str(exc)) from exc
        app, elements = tree.snapshot(screen.pt_w, screen.pt_h)
        if not elements:
            return f"App activa: {app}. No expone elementos de accesibilidad; usa screenshot."
        lines = [f"App activa: {app}. {len(elements)} elementos:"]
        for i, el in enumerate(elements):
            x, y = screen.to_shot(*el.center_pt)
            lines.append(f"[{i}] {el.role.removeprefix('AX')} {el.label!r} @ ({x}, {y})")
        return "\n".join(lines)

    @beta_tool
    def ui_press(element_id: int) -> str:
        """Press an element from the latest `ui_elements` list by its id, through the
        Accessibility API (AXPress). Use it for buttons, menu items, links and checkboxes. It
        does not type text; for fields, click them and then use `type`.

        Args:
            element_id: The id in brackets from the latest ui_elements output.
        """
        try:
            kill.check()
            if confirm_press is not None:
                if not (0 <= element_id < len(tree.last)):
                    raise IndexError("id fuera de rango: vuelve a llamar a ui_elements")
                el = tree.last[element_id]
                if not confirm_press(f"pulsar [{element_id}] {el.role} {el.label!r}"):
                    raise ToolError("El usuario no ha dado permiso. No lo reintentes salvo que te lo pida.")
            result = tree.press(element_id)
        except Aborted as exc:
            raise ToolError(str(exc)) from exc
        except (IndexError, ValueError, RuntimeError) as exc:
            raise ToolError(str(exc)) from exc
        time.sleep(SETTLE_S)
        return result

    return [ui_elements, ui_press]
