"""Bienvenida: la primera vez (o si falta algún permiso) pide, uno por uno, todo lo que Orbe
necesita, marca cada permiso en cuanto se concede y reinicia la app si macOS lo exige."""

from __future__ import annotations

from typing import Callable

import objc
from AppKit import (
    NSApp,
    NSBackingStoreBuffered,
    NSButton,
    NSColor,
    NSFont,
    NSImage,
    NSImageSymbolConfiguration,
    NSImageView,
    NSLayoutConstraint,
    NSLineBreakByWordWrapping,
    NSStackView,
    NSTextField,
    NSTimer,
    NSUserInterfaceLayoutOrientationVertical,
    NSView,
    NSWindow,
    NSWindowStyleMaskClosable,
    NSWindowStyleMaskFullSizeContentView,
    NSWindowStyleMaskTitled,
)
from Foundation import NSObject

from . import permissions
from .i18n import tr
from .icon import draw_icon

WIDTH = 480
# Orden en que se piden: primero el aviso rápido del micrófono, al final el que exige reiniciar.
ORDER = ["microphone", "accessibility", "screen"]


def text(value: str, size: float = 13, secondary: bool = False, bold: bool = False, wrap: float | None = None):
    field = NSTextField.labelWithString_(value)
    field.setFont_(NSFont.boldSystemFontOfSize_(size) if bold else NSFont.systemFontOfSize_(size))
    if secondary:
        field.setTextColor_(NSColor.secondaryLabelColor())
    if wrap:
        field.setLineBreakMode_(NSLineBreakByWordWrapping)
        field.setPreferredMaxLayoutWidth_(wrap)
        field.setMaximumNumberOfLines_(0)
    return field


def symbol(name: str, size: float, color=None):
    image = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
    image = image.imageWithSymbolConfiguration_(NSImageSymbolConfiguration.configurationWithPointSize_weight_(size, 0))
    view = NSImageView.imageViewWithImage_(image)
    if color is not None:
        view.setContentTintColor_(color)
    return view


def vstack(views, spacing: float, alignment: int = 1):
    s = NSStackView.stackViewWithViews_(views)
    s.setOrientation_(NSUserInterfaceLayoutOrientationVertical)
    s.setAlignment_(alignment)
    s.setSpacing_(spacing)
    return s


class OnboardingController(NSObject):
    def initWithQuit_onDone_(self, quit_app: Callable[[], None], on_done: Callable[[], None]):
        self = objc.super(OnboardingController, self).init()
        if self is None:
            return None
        self.quit_app = quit_app
        self.on_done = on_done
        self.rows: dict[str, tuple] = {}
        self.asked_screen = False
        self.chain = False      # tras «Empezar», pide el siguiente en cuanto se concede uno
        self.pending = None     # el permiso que se acaba de pedir
        self.window = None
        self.timer = None
        return self

    # ---- ventana ------------------------------------------------------------------------

    def show(self) -> None:
        if self.window is None:
            self.build()
        self.refresh_(None)
        NSApp.activateIgnoringOtherApps_(True)
        self.window.center()
        self.window.makeKeyAndOrderFront_(None)
        if self.timer is None:
            self.timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                1.0, self, "refresh:", None, True)

    @objc.python_method
    def build(self) -> None:
        w = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            ((0, 0), (WIDTH, 400)),
            NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskFullSizeContentView,
            NSBackingStoreBuffered, False)
        w.setTitle_(tr("Bienvenido a Orbe"))
        w.setTitlebarAppearsTransparent_(True)
        w.setTitleVisibility_(1)  # oculto
        w.setReleasedWhenClosed_(False)
        w.setDelegate_(self)
        for kind in (1, 2):  # sin minimizar ni ampliar
            w.standardWindowButton_(kind).setHidden_(True)

        icon = NSImageView.imageViewWithImage_(draw_icon(88))
        title = text(tr("Bienvenido a Orbe"), 22, bold=True)
        intro = text(tr("Para manejar tu Mac, Orbe necesita estos permisos de macOS. "
                     "Pulsa el botón y sigue los pasos: solo hay que hacerlo una vez."),
                     13, secondary=True, wrap=WIDTH - 80)
        intro.setAlignment_(1)  # centrado

        rows = []
        for key, name, why, required in permissions.PERMISSIONS:
            mark = symbol("circle", 20, NSColor.tertiaryLabelColor())
            label = text(tr(name) + ("" if required else tr(" (opcional)")), 14, bold=True)
            detail = text(tr(why), 12, secondary=True, wrap=WIDTH - 230)
            button = NSButton.buttonWithTitle_target_action_(tr("Permitir"), self, "grantOne:")
            button.setIdentifier_(key)
            button.setBezelStyle_(1)
            row = NSStackView.stackViewWithViews_([mark, vstack([label, detail], 2), NSView.alloc().init(), button])
            row.setSpacing_(12)
            row.setAlignment_(10)  # centrado vertical (NSLayoutAttributeCenterY)
            row.setTranslatesAutoresizingMaskIntoConstraints_(False)
            row.widthAnchor().constraintEqualToConstant_(WIDTH - 64).setActive_(True)
            rows.append(row)
            self.rows[key] = (mark, button, detail, tr(why))

        self.note = text("", 12, secondary=True, wrap=WIDTH - 80)
        self.note.setAlignment_(1)
        self.later = NSButton.buttonWithTitle_target_action_(tr("Más tarde"), self, "later:")
        self.later.setBezelStyle_(1)
        self.primary = NSButton.buttonWithTitle_target_action_(tr("Empezar"), self, "primary:")
        self.primary.setBezelStyle_(1)
        self.primary.setKeyEquivalent_("\r")
        buttons = NSStackView.stackViewWithViews_([self.later, self.primary])
        buttons.setSpacing_(10)

        content = vstack([icon, title, intro, vstack(rows, 14), self.note, buttons], 14, alignment=9)
        content.setCustomSpacing_afterView_(6, title)
        content.setCustomSpacing_afterView_(22, intro)
        content.setCustomSpacing_afterView_(18, content.arrangedSubviews()[3])
        content.setTranslatesAutoresizingMaskIntoConstraints_(False)
        root = NSView.alloc().init()
        root.addSubview_(content)
        NSLayoutConstraint.activateConstraints_([
            content.topAnchor().constraintEqualToAnchor_constant_(root.topAnchor(), 40),
            content.bottomAnchor().constraintEqualToAnchor_constant_(root.bottomAnchor(), -24),
            content.centerXAnchor().constraintEqualToAnchor_(root.centerXAnchor()),
            root.widthAnchor().constraintEqualToConstant_(WIDTH),
        ])
        w.setContentView_(root)
        self.window = w

    # ---- estado -------------------------------------------------------------------------

    @objc.python_method
    def next_missing(self, state: dict) -> str | None:
        for key in ORDER:
            if state[key] not in ("ok", "unknown"):
                return key
        return None

    def refresh_(self, timer) -> None:
        if self.window is None:
            return
        state = permissions.status()
        for key, (mark, button, detail, why) in self.rows.items():
            ok = state[key] == "ok"
            waiting_restart = key == "screen" and not ok and self.asked_screen
            name = "checkmark.circle.fill" if ok else ("arrow.clockwise.circle" if waiting_restart else "circle")
            color = (NSColor.systemGreenColor() if ok else
                     NSColor.systemOrangeColor() if waiting_restart else NSColor.tertiaryLabelColor())
            image = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
            mark.setImage_(image.imageWithSymbolConfiguration_(
                NSImageSymbolConfiguration.configurationWithPointSize_weight_(20, 0)))
            mark.setContentTintColor_(color)
            button.setHidden_(ok)
            detail.setStringValue_(tr("Actívalo en Ajustes y pulsa Reiniciar Orbe: macOS lo aplica al reiniciar.")
                                   if waiting_restart else why)

        missing = self.next_missing(state)
        required_ok = permissions.all_required_granted()
        # Encadenado: si el que se pidió ya está concedido, pide el siguiente y vuelve al frente.
        if self.chain and self.pending and state[self.pending] == "ok":
            self.pending = None
            NSApp.activateIgnoringOtherApps_(True)
            self.window.makeKeyAndOrderFront_(None)
            if missing and not (missing == "screen" and self.asked_screen):
                self.grant(missing)
                return
        if missing is None:
            self.primary.setTitle_(tr("Listo"))
            self.note.setStringValue_(tr("Todo preparado. Mantén ⌥ derecha y habla, o escribe en la barra."))
        elif missing == "screen" and self.asked_screen:
            self.primary.setTitle_(tr("Reiniciar Orbe"))
            self.note.setStringValue_(tr("Cuando Grabación de pantalla esté activada para Orbe en Ajustes, "
                                      "reinicia la app."))
        else:
            name = next(n for k, n, _, _ in permissions.PERMISSIONS if k == missing)
            started = any(v == "ok" for v in state.values())
            self.primary.setTitle_(tr("Permitir {name}", name=tr(name)) if started or self.chain else tr("Empezar"))
            if not self.chain and not started:
                self.note.setStringValue_(tr("Al pulsar Empezar, macOS te pedirá cada permiso. Cuando se abra "
                                          "Ajustes del Sistema, activa Orbe y vuelve: seguirá solo."))
            else:
                self.note.setStringValue_(tr("Se abrirá Ajustes del Sistema: activa Orbe en la lista y vuelve aquí. "
                                          "Esta ventana se actualiza sola.") if missing != "microphone" else
                                          tr("macOS te preguntará si Orbe puede usar el micrófono."))
        self.later.setHidden_(missing is None or (required_ok and missing == "microphone"))
        if required_ok and missing == "microphone":
            self.later.setHidden_(False)
            self.later.setTitle_(tr("Sin voz"))
        else:
            self.later.setTitle_(tr("Más tarde"))

    # ---- acciones -----------------------------------------------------------------------

    @objc.python_method
    def grant(self, key: str) -> None:
        if key == "screen":
            self.asked_screen = True
        self.pending = key
        permissions.request(key)
        self.refresh_(None)

    def grantOne_(self, sender):
        self.grant(str(sender.identifier()))

    def primary_(self, sender):
        state = permissions.status()
        missing = self.next_missing(state)
        if missing is None:
            self.finish()
        elif missing == "screen" and self.asked_screen:
            permissions.relaunch(self.quit_app)
        else:
            self.chain = True
            self.grant(missing)

    def later_(self, sender):
        self.finish()

    @objc.python_method
    def finish(self) -> None:
        if self.timer is not None:
            self.timer.invalidate()
            self.timer = None
        self.window.orderOut_(None)
        self.on_done()

    def windowWillClose_(self, notification):
        if self.timer is not None:
            self.timer.invalidate()
            self.timer = None
        self.on_done()
