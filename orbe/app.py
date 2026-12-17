"""Orbe: la app con interfaz.

- Una barra flotante abajo en el centro: escribes ahí o mantienes pulsada la tecla ⌥ derecha
  para hablar (suelta para enviar). Muestra en directo qué está haciendo.
- El agente tiene su propio cursor (una flecha violeta) que se desliza a cada objetivo, con una
  onda en cada clic, y un borde luminoso alrededor de la pantalla mientras trabaja. Tu puntero
  vuelve a su sitio después de cada clic.
- Esc dos veces seguidas, el botón de parar, o el ratón en la esquina superior izquierda: para al
  instante.
- Puedes darle instrucciones nuevas mientras trabaja.

Usa tu suscripción de Claude Code (sin API key).
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import tempfile
import threading
import time

import objc
from AppKit import (
    NSApp,
    NSApplication,
    NSApplicationActivateIgnoringOtherApps,
    NSApplicationActivationPolicyAccessory,
    NSBackingStoreBuffered,
    NSButton,
    NSColor,
    NSEvent,
    NSEventMaskFlagsChanged,
    NSEventMaskKeyDown,
    NSEventModifierFlagCommand,
    NSEventModifierFlagControl,
    NSEventModifierFlagOption,
    NSAppearance,
    NSAppearanceNameDarkAqua,
    NSAttributedString,
    NSBezierPath,
    NSEdgeInsets,
    NSImageResizingModeStretch,
    NSFont,
    NSFontAttributeName,
    NSFontWeightMedium,
    NSFontWeightSemibold,
    NSForegroundColorAttributeName,
    NSImage,
    NSImageOnly,
    NSImageSymbolConfiguration,
    NSMenu,
    NSMenuItem,
    NSStatusBar,
    NSVariableStatusItemLength,
    NSLineBreakByTruncatingTail,
    NSMakeRect,
    NSPanel,
    NSScreen,
    NSScreenSaverWindowLevel,
    NSTextField,
    NSView,
    NSVisualEffectBlendingModeBehindWindow,
    NSVisualEffectMaterialHUDWindow,
    NSVisualEffectStateActive,
    NSVisualEffectView,
    NSWindow,
    NSWindowCollectionBehaviorCanJoinAllSpaces,
    NSWindowCollectionBehaviorFullScreenAuxiliary,
    NSWindowCollectionBehaviorStationary,
    NSWindowSharingNone,
    NSWindowSharingReadOnly,
    NSWindowStyleMaskBorderless,
    NSWindowStyleMaskNonactivatingPanel,
    NSWorkspace,
)
from Foundation import NSObject, NSURL
from PyObjCTools import AppHelper, MachSignals
import Quartz
from Quartz import CABasicAnimation, CAGradientLayer, CALayer, CAShapeLayer, CATransaction

from .i18n import tr
from .ax import is_trusted
from .claude_session import ClaudeSession
from .ui_events import authentic, listener
from .voice import Speaker

from .icon import draw_icon as app_icon
from .settings import PTT_KEYCODES, PTT_LABELS, Settings, ptt_label
from .settings_window import SettingsWindowController
from . import permissions
from .onboarding import OnboardingController

ACCENT = (0.58, 0.36, 1.0)  # violeta
ESC_KEYCODE = 53
PREVIEW = os.environ.get("ORBE_PREVIEW") == "1"
# Para grabar vídeos de demostración: la interfaz de Orbe sale en las grabaciones de pantalla.
CAPTURABLE = PREVIEW or os.environ.get("ORBE_CAPTURABLE") == "1"  # para hacer capturas de la propia interfaz
STOP_FILE = os.path.join(tempfile.gettempdir(), f"orbe-stop-{os.getuid()}")

TOOL_STATUS = {
    "open_app": lambda i: tr("Abriendo {x}", x=i.get('name') or tr('la app')),
    "open_url": lambda i: tr("Abriendo {x}", x=i.get('url') or tr('la web')),
    "ui_elements": lambda i: tr("Leyendo la ventana"),
    "ui_press": lambda i: tr("Pulsando"),
    "screenshot": lambda i: tr("Mirando la pantalla"),
    "zoom": lambda i: tr("Leyendo de cerca"),
    "act": lambda i: _describe_act(i.get("steps") or []),
}


def _describe_act(steps: list) -> str:
    for s in steps:
        a = s.get("action")
        if a == "type":
            return tr("Escribiendo «{x}»", x=(s.get('text') or '')[:40])
    if steps:
        return {"click": tr("Haciendo clic"), "double_click": tr("Haciendo doble clic"), "scroll": tr("Desplazando"),
                "key": tr("Pulsando {x}", x=steps[0].get('text', '')), "drag": tr("Arrastrando")}.get(steps[0].get("action"), "Actuando")
    return tr("Actuando")


def symbol_image(name: str, size: float, template: bool = False, weight=None):
    """Icono SF Symbols del sistema, como los de las apps de Apple."""
    image = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
    cfg = NSImageSymbolConfiguration.configurationWithPointSize_weight_(size, weight or NSFontWeightMedium)
    image = image.imageWithSymbolConfiguration_(cfg)
    image.setTemplate_(template)
    return image


def cg(rgb, alpha=1.0):
    return NSColor.colorWithSRGBRed_green_blue_alpha_(*rgb, alpha).CGColor()


# ---------------------------------------------------------------------------------------
# Ventanas
# ---------------------------------------------------------------------------------------

ARROW = [(0, 0), (0, 22), (6, 17), (10, 26), (14, 24), (10, 15), (17, 15)]

PALETTES = {
    "idle": [(0.55, 0.35, 1.0), (0.25, 0.60, 1.0), (0.85, 0.40, 0.95), (0.55, 0.35, 1.0)],
    "thinking": [(0.62, 0.30, 1.0), (0.25, 0.55, 1.0), (0.95, 0.40, 0.85), (0.62, 0.30, 1.0)],
    "acting": [(0.20, 0.60, 1.0), (0.50, 0.30, 1.0), (0.20, 0.85, 0.95), (0.20, 0.60, 1.0)],
    "listening": [(1.0, 0.25, 0.35), (1.0, 0.55, 0.30), (0.95, 0.30, 0.65), (1.0, 0.25, 0.35)],
    "error": [(1.0, 0.55, 0.20), (1.0, 0.75, 0.30), (1.0, 0.45, 0.25), (1.0, 0.55, 0.20)],
}


class Orb:
    """Una esfera con un gradiente que gira: tranquila en reposo, viva cuando trabaja."""

    def __init__(self, frame) -> None:
        size = frame.size.width
        self.view = NSView.alloc().initWithFrame_(frame)
        self.view.setWantsLayer_(True)
        host = self.view.layer()
        host.setShadowOpacity_(0.9)
        host.setShadowRadius_(8)
        host.setShadowOffset_((0, 0))

        clip = CALayer.layer()
        clip.setFrame_(((0, 0), (size, size)))
        clip.setCornerRadius_(size / 2)
        clip.setMasksToBounds_(True)
        host.addSublayer_(clip)

        self.spin = CAGradientLayer.layer()
        self.spin.setType_("conic")
        self.spin.setStartPoint_((0.5, 0.5))
        self.spin.setEndPoint_((0.5, 0.0))
        self.spin.setFrame_(((-size * 0.25, -size * 0.25), (size * 1.5, size * 1.5)))
        clip.addSublayer_(self.spin)

        shine = CAGradientLayer.layer()  # brillo suave arriba a la izquierda: volumen de esfera
        shine.setType_("radial")
        shine.setColors_([cg((1, 1, 1), 0.55), cg((1, 1, 1), 0.0)])
        shine.setStartPoint_((0.32, 0.72))
        shine.setEndPoint_((0.95, 0.05))
        shine.setFrame_(((0, 0), (size, size)))
        clip.addSublayer_(shine)
        self.host = host
        self.state = None

    def set_state(self, state: str) -> None:
        if state == self.state:
            return
        self.state = state
        colors = PALETTES[state]
        CATransaction.begin()
        CATransaction.setAnimationDuration_(0.5)
        self.spin.setColors_([cg(c) for c in colors])
        self.host.setShadowColor_(cg(colors[0]))
        self.host.setShadowRadius_(4 if state == "idle" else 10)
        self.view.setAlphaValue_(0.9 if state == "idle" else 1.0)
        CATransaction.commit()
        turn = CABasicAnimation.animationWithKeyPath_("transform.rotation.z")
        turn.setFromValue_(0)
        turn.setToValue_(-6.283185307)
        turn.setDuration_({"idle": 8.0, "listening": 1.2, "error": 4.0}.get(state, 2.0))
        turn.setRepeatCount_(1e9)
        self.spin.addAnimation_forKey_(turn, "spin")
        self.host.removeAnimationForKey_("breathe")
        if state in ("listening", "thinking", "acting"):
            breathe = CABasicAnimation.animationWithKeyPath_("transform.scale")
            breathe.setFromValue_(0.92)
            breathe.setToValue_(1.06)
            breathe.setDuration_(0.5 if state == "listening" else 0.9)
            breathe.setAutoreverses_(True)
            breathe.setRepeatCount_(1e9)
            self.host.addAnimation_forKey_(breathe, "breathe")


def gb(n: int) -> str:
    from .i18n import language
    value = f"{n / 1e9:.1f}"
    return value.replace(".", ",") if language() == "es" else value


def pill_mask(radius: float):
    """Máscara estirable con forma de píldora para NSVisualEffectView."""
    size = radius * 2 + 1

    def draw(rect):
        NSColor.blackColor().set()
        NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(rect, radius, radius).fill()
        return True

    image = NSImage.imageWithSize_flipped_drawingHandler_((size, size), False, draw)
    image.setCapInsets_(NSEdgeInsets(radius, radius, radius, radius))
    image.setResizingMode_(NSImageResizingModeStretch)
    return image


def menu_bar_icon():
    """La flecha del agente con un destello, como plantilla vectorial para la barra de menús
    (se dibuja a la resolución de cada pantalla, nítida también en Retina)."""
    size = 18

    def draw(rect):
        NSColor.blackColor().set()
        arrow = NSBezierPath.bezierPath()
        scale, ox, oy = 0.56, 3.0, 1.5
        for i, (x, y) in enumerate(ARROW):
            point = (ox + x * scale, size - oy - y * scale)
            arrow.moveToPoint_(point) if i == 0 else arrow.lineToPoint_(point)
        arrow.closePath()
        arrow.fill()
        spark = NSBezierPath.bezierPath()  # destello de cuatro puntas arriba a la derecha
        cx, cy, r, k = 13.8, 13.8, 3.8, 1.0
        for i, (dx, dy) in enumerate([(0, r), (k, k), (r, 0), (k, -k), (0, -r), (-k, -k), (-r, 0), (-k, k)]):
            point = (cx + dx, cy + dy)
            spark.moveToPoint_(point) if i == 0 else spark.lineToPoint_(point)
        spark.closePath()
        spark.fill()
        return True

    image = NSImage.imageWithSize_flipped_drawingHandler_((size, size), False, draw)
    image.setTemplate_(True)
    return image


class Panel(NSPanel):
    def canBecomeKeyWindow(self):
        return True

    def canBecomeMainWindow(self):
        return False


class Overlay:
    """Ventana transparente a pantalla completa que no recibe clics: cursor del agente, ondas
    y borde luminoso."""

    def __init__(self) -> None:
        screen = NSScreen.screens()[0]  # la pantalla principal (la de las coordenadas del agente)
        self.frame = screen.frame()
        self.h = self.frame.size.height
        w = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            self.frame, NSWindowStyleMaskBorderless, NSBackingStoreBuffered, False)
        w.setOpaque_(False)
        w.setBackgroundColor_(NSColor.clearColor())
        w.setIgnoresMouseEvents_(True)
        w.setLevel_(NSScreenSaverWindowLevel)
        w.setSharingType_(NSWindowSharingReadOnly if CAPTURABLE else NSWindowSharingNone)  # fuera de las capturas del agente
        w.setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces
                                 | NSWindowCollectionBehaviorStationary
                                 | NSWindowCollectionBehaviorFullScreenAuxiliary)
        view = w.contentView()
        view.setWantsLayer_(True)
        # AppKit controla la capa de la vista y le quita el volteo; por eso usamos una capa
        # propia con el origen arriba a la izquierda, como las coordenadas del agente.
        self.root = CALayer.layer()
        self.root.setFrame_(((0, 0), (self.frame.size.width, self.frame.size.height)))
        self.root.setGeometryFlipped_(True)
        view.layer().addSublayer_(self.root)
        self.window = w

        # Borde luminoso
        self.border = CALayer.layer()
        self.border.setFrame_(((0, 0), (self.frame.size.width, self.h)))
        self.border.setBorderWidth_(5)
        self.border.setCornerRadius_(12)
        self.border.setBorderColor_(cg(ACCENT, 0.9))
        self.border.setShadowColor_(cg(ACCENT))
        self.border.setShadowRadius_(14)
        self.border.setShadowOpacity_(1.0)
        self.border.setShadowOffset_((0, 0))
        self.border.setOpacity_(0)
        self.root.addSublayer_(self.border)

        # Cursor del agente: una flecha violeta con borde blanco
        path = Quartz.CGPathCreateMutable()
        for i, (x, y) in enumerate(ARROW):
            (Quartz.CGPathMoveToPoint if i == 0 else Quartz.CGPathAddLineToPoint)(path, None, x, y)
        Quartz.CGPathCloseSubpath(path)
        self.cursor = CAShapeLayer.layer()
        self.cursor.setPath_(path)
        self.cursor.setFillColor_(cg(ACCENT))
        self.cursor.setStrokeColor_(cg((1, 1, 1)))
        self.cursor.setLineWidth_(1.5)
        self.cursor.setShadowOpacity_(0.5)
        self.cursor.setShadowRadius_(3)
        self.cursor.setShadowOffset_((0, 2))
        self.cursor.setAnchorPoint_((0, 0))
        self.cursor.setBounds_(((0, 0), (17, 26)))
        self.cursor.setPosition_((self.frame.size.width / 2, self.h / 2))
        self.cursor.setOpacity_(0)
        self.root.addSublayer_(self.cursor)

        w.orderFrontRegardless()

    def set_active(self, active: bool) -> None:
        CATransaction.begin()
        CATransaction.setAnimationDuration_(0.4)
        self.border.setOpacity_(1.0 if active else 0.0)
        if not active:
            self.cursor.setOpacity_(0.0)
        CATransaction.commit()
        if active:
            pulse = CABasicAnimation.animationWithKeyPath_("shadowRadius")
            pulse.setFromValue_(8)
            pulse.setToValue_(22)
            pulse.setDuration_(1.1)
            pulse.setAutoreverses_(True)
            pulse.setRepeatCount_(1e9)
            self.border.addAnimation_forKey_(pulse, "pulse")
        else:
            self.border.removeAnimationForKey_("pulse")

    def move_to(self, x: float, y: float) -> None:
        CATransaction.begin()
        CATransaction.setAnimationDuration_(0.35)
        self.cursor.setOpacity_(1.0)
        self.cursor.setPosition_((x, y))
        CATransaction.commit()

    def ripple(self, x: float, y: float) -> None:
        r = 18
        ring = CAShapeLayer.layer()
        ring.setPath_(Quartz.CGPathCreateWithEllipseInRect(((-r, -r), (2 * r, 2 * r)), None))
        ring.setFillColor_(cg(ACCENT, 0.25))
        ring.setStrokeColor_(cg(ACCENT))
        ring.setLineWidth_(3)
        ring.setPosition_((x, y))
        self.root.addSublayer_(ring)
        CATransaction.begin()
        CATransaction.setCompletionBlock_(lambda: ring.removeFromSuperlayer())
        grow = CABasicAnimation.animationWithKeyPath_("transform.scale")
        grow.setFromValue_(0.3)
        grow.setToValue_(1.8)
        fade = CABasicAnimation.animationWithKeyPath_("opacity")
        fade.setFromValue_(1.0)
        fade.setToValue_(0.0)
        for anim in (grow, fade):
            anim.setDuration_(0.55)
            anim.setFillMode_("forwards")
            anim.setRemovedOnCompletion_(False)
            ring.addAnimation_forKey_(anim, anim.keyPath())
        CATransaction.commit()


class Controller(NSObject):
    """La barra flotante y todo lo que la conecta: Claude Code, la voz y los atajos."""

    def initWithArgs_(self, args):
        self = objc.super(Controller, self).init()
        if self is None:
            return None
        self.args = args
        self.voice = None
        self.voice_status = None
        self.handsfree = None
        self.handsfree_muted = False
        self.wake_until = 0.0
        self.listening = False
        self.speaker = Speaker()
        self.settings = Settings()
        # Lo que se pase en la línea de órdenes se guarda como ajuste.
        for key, value in (("speak", args.speak), ("model", args.model), ("confirm", args.confirm)):
            if value is not None:
                self.settings.set(key, value)
        if args.no_voice:
            self.settings.values["dictation"] = False  # solo esta vez, no se guarda
        self.speak_enabled = self.settings["speak"]
        self.speaker.voice = self.settings["say_voice"]
        self.speaker.rate = self.settings["say_rate"]
        self.prefs = SettingsWindowController.alloc().initWithSettings_onChange_(
            self.settings, lambda key: self.on_setting_changed(key))
        self.last_esc = 0.0
        self.last_agent_key = 0.0
        self.overlay = Overlay()
        self.build_panel()
        self.build_menu_bar()

        sock, port, token = listener()
        threading.Thread(target=self.listen_ui, args=(sock, token), daemon=True).start()
        self.session = ClaudeSession(on_event=lambda ev: AppHelper.callAfter(self.on_claude, ev),
                                     settings=self.settings, ui_port=port, ui_token=token,
                                     stop_file=STOP_FILE)
        if PREVIEW:
            state, _, text = os.environ.get("ORBE_PREVIEW_STATE", "idle:").partition(":")
            self.set_state(state, text)
            if state in ("thinking", "acting"):
                self.overlay.set_active(True)
                self.overlay.move_to(200, 200)
            if os.environ.get("ORBE_PREVIEW_PROGRESS"):
                self.voice_progress(int(float(os.environ["ORBE_PREVIEW_PROGRESS"]) * 1_613_980_000), 1_613_980_000)
            if os.environ.get("ORBE_PREVIEW_ONBOARDING"):
                self.settings.values["onboarded"] = False
                self.check_permissions()
            tab = os.environ.get("ORBE_PREVIEW_SETTINGS")
            if tab is not None:
                self.prefs.show()
                self.prefs.tabs.setSelectedTabViewItemIndex_(int(tab))
            return self
        self.install_hotkeys()
        if os.environ.get("ORBE_DEMO_TASK"):
            AppHelper.callLater(float(os.environ.get("ORBE_DEMO_DELAY", "2.5")), self.demo_type,
                                os.environ["ORBE_DEMO_TASK"], 0)
        if not self.settings["show_bar_on_start"]:
            self.togglePanel_(None)
        self.check_permissions()
        if self.settings["dictation"]:
            threading.Thread(target=self.load_voice, daemon=True).start()
        return self

    @objc.python_method
    def demo_type(self, task: str, i: int) -> None:
        """Modo demo: escribe la orden en la barra letra a letra y la envía."""
        self.panel.makeKeyAndOrderFront_(None)
        self.field.setStringValue_(task[: i + 1])
        if i + 1 < len(task):
            AppHelper.callLater(0.045, self.demo_type, task, i + 1)
        else:
            AppHelper.callLater(0.5, self.submit_, None)

    # ---- ajustes ------------------------------------------------------------------------

    def openSettings_(self, sender):
        self.prefs.show()

    @objc.python_method
    def on_setting_changed(self, key: str) -> None:
        """Aplica un ajuste nada más cambiarlo, sin reiniciar la app."""
        value = self.settings[key]
        if key == "speak":
            self.speak_enabled = value
            if not value:
                self.speaker.shut_up()
            self.update_speak_button()
        elif key == "say_voice":
            self.speaker.voice = value
        elif key == "say_rate":
            self.speaker.rate = value
        elif key == "ptt_key":
            self.set_placeholder(self.idle_placeholder())
        elif key in ("listen_mode", "wake_word"):
            self.always_menu_item.setState_(1 if self.settings["listen_mode"] == "always" else 0)
            self.handsfree_muted = False
            self.update_handsfree()
        elif key in ("dictation", "language", "whisper_model"):
            if self.handsfree is not None:
                self.handsfree.stop()
                self.handsfree = None
            self.voice = None
            self.update_mic_button()
            if self.settings["dictation"]:
                threading.Thread(target=self.load_voice, daemon=True).start()
        elif key in ("model", "effort", "extra_instructions", "confirm", "keep_cursor", "claude_path"):
            self.session.restart()  # la conversación sigue; el proceso nuevo usa los ajustes nuevos

    # ---- barra ------------------------------------------------------------------------

    @objc.python_method
    def build_panel(self) -> None:
        W, H = 600, 64
        vis = NSScreen.mainScreen().visibleFrame()
        rect = NSMakeRect(vis.origin.x + (vis.size.width - W) / 2, vis.origin.y + 32, W, H)
        p = Panel.alloc().initWithContentRect_styleMask_backing_defer_(
            rect, NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel, NSBackingStoreBuffered, False)
        p.setLevel_(NSScreenSaverWindowLevel + 1)
        p.setOpaque_(False)
        p.setBackgroundColor_(NSColor.clearColor())
        p.setHasShadow_(True)
        p.setMovableByWindowBackground_(True)
        p.setHidesOnDeactivate_(False)
        p.setAppearance_(NSAppearance.appearanceNamed_(NSAppearanceNameDarkAqua))
        p.setSharingType_(NSWindowSharingReadOnly if CAPTURABLE else NSWindowSharingNone)
        p.setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces
                                 | NSWindowCollectionBehaviorFullScreenAuxiliary)

        # Fondo: desenfoque del sistema + tinte oscuro + filo de luz, en forma de píldora.
        fx = NSVisualEffectView.alloc().initWithFrame_(NSMakeRect(0, 0, W, H))
        fx.setMaterial_(NSVisualEffectMaterialHUDWindow)
        fx.setBlendingMode_(NSVisualEffectBlendingModeBehindWindow)
        fx.setState_(NSVisualEffectStateActive)
        # El desenfoque ignora el redondeo de la capa: sin máscara se ve un rectángulo translúcido.
        fx.setMaskImage_(pill_mask(H / 2))
        p.setContentView_(fx)
        tint = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, W, H))
        tint.setWantsLayer_(True)
        tint.layer().setBackgroundColor_(cg((0.06, 0.06, 0.08), 0.72))
        tint.layer().setCornerRadius_(H / 2)
        tint.layer().setBorderWidth_(1)
        tint.layer().setBorderColor_(cg((1, 1, 1), 0.10))
        fx.addSubview_(tint)

        self.orb = Orb(NSMakeRect(16, (H - 32) / 2, 32, 32))
        fx.addSubview_(self.orb.view)

        text_x, text_w = 62, W - 62 - 146
        self.status = NSTextField.labelWithString_("")
        self.status.setFrame_(NSMakeRect(text_x + 2, 35, text_w, 16))
        self.status.setFont_(NSFont.systemFontOfSize_weight_(11.5, NSFontWeightMedium))
        self.status.setTextColor_(NSColor.colorWithWhite_alpha_(1, 0.5))
        self.status.setLineBreakMode_(NSLineBreakByTruncatingTail)
        self.status.setMaximumNumberOfLines_(1)
        fx.addSubview_(self.status)

        self.field = NSTextField.alloc().initWithFrame_(NSMakeRect(text_x, 11, text_w, 22))
        self.field.setBezeled_(False)
        self.field.setBordered_(False)
        self.field.setDrawsBackground_(False)
        self.field.setFocusRingType_(1)  # NSFocusRingTypeNone
        self.field.setFont_(NSFont.systemFontOfSize_(15))
        self.field.setTextColor_(NSColor.whiteColor())
        self.field.setTarget_(self)
        self.field.setAction_("submit:")
        fx.addSubview_(self.field)

        # Progreso (descarga del modelo de voz): una línea fina bajo el texto.
        self.progress_track = CALayer.layer()
        self.progress_track.setFrame_(((text_x + 2, 8), (text_w - 4, 3)))
        self.progress_track.setCornerRadius_(1.5)
        self.progress_track.setBackgroundColor_(cg((1, 1, 1), 0.10))
        self.progress_fill = CALayer.layer()
        self.progress_fill.setFrame_(((0, 0), (0, 3)))
        self.progress_fill.setCornerRadius_(1.5)
        self.progress_fill.setBackgroundColor_(cg(ACCENT))
        self.progress_track.addSublayer_(self.progress_fill)
        tint.layer().addSublayer_(self.progress_track)
        self.progress_track.setHidden_(True)
        self.progress_width = text_w - 4

        y = (H - 34) / 2
        self.speak_button = self.make_button("speaker.wave.2", W - 136, y, "speakClicked:")
        self.mic = self.make_button("mic", W - 94, y, "micClicked:")
        self.mic.setToolTip_(tr("Hablar (o mantén pulsada la tecla para hablar)"))
        self.stop = self.make_button("stop.fill", W - 52, y, "stopClicked:")
        self.stop.setToolTip_(tr("Parar (o Esc dos veces)"))
        self.style_button(self.stop, "stop.fill", bg=(1, 1, 1), bg_alpha=0.92, fg=NSColor.blackColor(), size=11)
        for b in (self.speak_button, self.mic, self.stop):
            fx.addSubview_(b)
        self.update_speak_button()

        self.panel = p
        self.panel_width = W
        self.set_state("idle", "")
        p.orderFrontRegardless()

    @objc.python_method
    def make_button(self, symbol, x, y, action):
        b = NSButton.alloc().initWithFrame_(NSMakeRect(x, y, 34, 34))
        b.setTitle_("")
        b.setBordered_(False)
        b.setImagePosition_(NSImageOnly)
        b.setWantsLayer_(True)
        b.layer().setCornerRadius_(17)
        b.setTarget_(self)
        b.setAction_(action)
        self.style_button(b, symbol)
        return b

    @objc.python_method
    def style_button(self, b, symbol, bg=(1, 1, 1), bg_alpha=0.08, fg=None, size=14):
        b.setImage_(symbol_image(symbol, size, template=True, weight=NSFontWeightSemibold))
        b.setContentTintColor_(fg or NSColor.colorWithWhite_alpha_(1, 0.82))
        b.layer().setBackgroundColor_(cg(bg, bg_alpha))

    # ---- icono en la barra de menús ----------------------------------------------------

    @objc.python_method
    def build_menu_bar(self) -> None:
        self.status_item = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
        self.status_item.button().setImage_(menu_bar_icon())
        self.status_item.button().setToolTip_("Orbe")
        menu = NSMenu.alloc().init()
        menu.setAutoenablesItems_(False)

        def item(title, action, key=""):
            it = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, action, key)
            it.setTarget_(self)
            menu.addItem_(it)
            return it

        self.voice_menu_item = item("", None)
        self.voice_menu_item.setEnabled_(False)
        self.voice_menu_item.setHidden_(True)
        self.toggle_panel_item = item(tr("Ocultar la barra"), "togglePanel:")
        menu.addItem_(NSMenuItem.separatorItem())
        self.speak_menu_item = item(tr("Leer las respuestas en voz alta"), "speakClicked:")
        self.always_menu_item = item(tr("Micrófono siempre abierto"), "toggleAlwaysListening:")
        self.always_menu_item.setState_(1 if self.settings["listen_mode"] == "always" else 0)
        item(tr("Nueva conversación"), "newConversation:")
        item(tr("Parar"), "stopClicked:")
        menu.addItem_(NSMenuItem.separatorItem())
        item(tr("Ajustes…"), "openSettings:", ",")
        menu.addItem_(NSMenuItem.separatorItem())
        item(tr("Salir de Orbe"), "quit:", "q")
        self.status_item.setMenu_(menu)

    def toggleAlwaysListening_(self, sender):
        mode = "ptt" if self.settings["listen_mode"] == "always" else "always"
        self.settings.set("listen_mode", mode)
        if mode == "always" and not self.settings["dictation"]:
            self.settings.set("dictation", True)
            self.on_setting_changed("dictation")
        self.on_setting_changed("listen_mode")

    def togglePanel_(self, sender):
        if self.panel.isVisible():
            self.panel.orderOut_(None)
            self.toggle_panel_item.setTitle_(tr("Mostrar la barra"))
        else:
            self.panel.orderFrontRegardless()
            self.toggle_panel_item.setTitle_(tr("Ocultar la barra"))

    def newConversation_(self, sender):
        self.stop_agent()
        self.session.new_conversation()
        self.set_state("idle", tr("Conversación nueva."))

    def quit_(self, sender):
        self.shutdown()
        NSApp.terminate_(None)

    @objc.python_method
    def shutdown(self) -> None:
        """Cierra todo lo que cuelga de la app: la voz, Claude Code y su servidor MCP."""
        self.speaker.shut_up()
        if self.handsfree is not None:
            self.handsfree.stop()
            self.handsfree = None
        if self.listening and self.voice is not None:
            try:
                self.voice.stop()
            except Exception:
                pass
        self.session.close()
        if os.path.exists(STOP_FILE):
            os.unlink(STOP_FILE)

    @objc.python_method
    def update_speak_button(self) -> None:
        on = self.speak_enabled
        self.style_button(self.speak_button, "speaker.wave.2" if on else "speaker.slash",
                          bg_alpha=0.08 if on else 0.04,
                          fg=NSColor.colorWithWhite_alpha_(1, 0.82 if on else 0.4))
        self.speak_button.setToolTip_(tr("Respuestas en voz alta: activadas") if on
                                      else tr("Respuestas en voz alta: desactivadas"))
        if getattr(self, "speak_menu_item", None) is not None:
            self.speak_menu_item.setState_(1 if on else 0)

    def speakClicked_(self, sender):
        self.speak_enabled = not self.speak_enabled
        if not self.speak_enabled:
            self.speaker.shut_up()
        self.settings.set("speak", self.speak_enabled)
        self.update_speak_button()

    @objc.python_method
    def idle_placeholder(self) -> str:
        if self.handsfree is not None:
            return tr("Te escucho: di «Orbe, …» o escribe") if self.settings["wake_word"] else tr("Te escucho: habla o escribe")
        return tr("Pide algo, o mantén {key} para hablar", key=ptt_label(self.settings["ptt_key"]))

    @objc.python_method
    def set_placeholder(self, text: str) -> None:
        self.field.setPlaceholderAttributedString_(NSAttributedString.alloc().initWithString_attributes_(
            text, {NSForegroundColorAttributeName: NSColor.colorWithWhite_alpha_(1, 0.38),
                   NSFontAttributeName: NSFont.systemFontOfSize_(15)}))

    @objc.python_method
    def set_state(self, state: str, text: str | None = None) -> None:
        self.orb.set_state(state)
        busy = state in ("thinking", "acting")
        self.stop.setHidden_(not busy)
        # Los botones van pegados a la derecha: sin el de parar, no queda hueco.
        right = self.panel_width - 52
        for b in ([self.stop] if busy else []) + [self.mic, self.speak_button]:
            b.setFrameOrigin_((right, b.frame().origin.y))
            right -= 42
        self.set_placeholder(tr("Dale otra instrucción, o pulsa Esc dos veces para parar") if busy
                             else self.idle_placeholder())
        if text is not None:
            # Con texto: dos líneas (estado arriba, campo abajo). Sin texto: el campo centrado.
            self.status.setHidden_(not text)
            self.field.setFrameOrigin_((self.field.frame().origin.x, 11 if text else 21))
            self.status.setStringValue_(text)
            self.status.setToolTip_(text)
            color = (1.0, 0.62, 0.35) if state == "error" else (1, 1, 1)
            self.status.setTextColor_(NSColor.colorWithSRGBRed_green_blue_alpha_(*color, 0.85 if state == "error" else 0.5))

    # ---- órdenes ------------------------------------------------------------------------

    def submit_(self, sender):
        text = str(self.field.stringValue()).strip()
        if not text:
            return
        self.field.setStringValue_("")
        self.send(text)
        # Devuelve el teclado a la app en la que estabas: ahí es donde actuará el agente.
        front = NSWorkspace.sharedWorkspace().frontmostApplication()
        if front is not None:
            front.activateWithOptions_(NSApplicationActivateIgnoringOtherApps)

    @objc.python_method
    def send(self, text: str) -> None:
        self.speaker.shut_up()  # una orden nueva corta lo que estuviera diciendo
        if os.path.exists(STOP_FILE):
            os.unlink(STOP_FILE)
        steering = self.session.busy
        self.session.ask(text)
        self.overlay.set_active(True)
        self.set_state("thinking", (tr("Nueva instrucción: ") if steering else "") + text)

    def stopClicked_(self, sender):
        self.stop_agent()

    @objc.python_method
    def stop_agent(self) -> None:
        self.speaker.shut_up()
        if not self.session.busy:
            return
        open(STOP_FILE, "w").close()  # el servidor MCP corta antes de la siguiente acción
        self.session.interrupt()
        self.overlay.set_active(False)
        self.set_state("idle", tr("Parado."))

    # ---- eventos de Claude Code ---------------------------------------------------------

    @objc.python_method
    def on_claude(self, ev: dict) -> None:
        kind = ev.get("type")
        if kind == "system" and ev.get("subtype") == "init":
            if not any(t.startswith("mcp__orbe") for t in ev.get("tools", [])):
                self.set_state("error", tr("Claude Code no ha cargado el servidor de Orbe."))
        elif kind == "system" and ev.get("subtype") == "thinking_tokens":
            if self.session.busy:
                self.set_state("thinking", tr("Pensando…"))
        elif kind == "assistant":
            for block in ev.get("message", {}).get("content", []):
                if block.get("type") == "tool_use":
                    name = block.get("name", "").removeprefix("mcp__orbe__")
                    describe = TOOL_STATUS.get(name)
                    self.set_state("acting", describe(block.get("input") or {}) if describe else name)
                elif block.get("type") == "text" and block.get("text", "").strip():
                    self.set_state("thinking", block["text"].strip())
                    if self.speak_enabled:
                        self.speaker.say(block["text"])
        elif kind == "user":
            for block in ev.get("message", {}).get("content", []):
                if isinstance(block, dict) and block.get("type") == "tool_result" and block.get("is_error"):
                    content = block.get("content")
                    text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
                    self.set_state("error", text[:200])
        elif kind == "result":
            self.overlay.set_active(False)
            text = str(ev.get("result") or "").strip()
            if ev.get("is_error") or ev.get("subtype") not in (None, "success"):
                if ev.get("subtype") == "error_during_execution":
                    self.set_state("idle", tr("Parado."))
                else:
                    self.set_state("error", text or f"Error: {ev.get('subtype')}")
            else:
                self.set_state("idle", text or "Hecho.")

    # ---- eventos del servidor MCP (dónde actúa) -----------------------------------------

    @objc.python_method
    def listen_ui(self, sock, token: str) -> None:
        while True:
            data, _ = sock.recvfrom(65536)
            try:
                ev = json.loads(data)
            except json.JSONDecodeError:
                continue
            if not isinstance(ev, dict) or not authentic(ev, token):
                continue  # no viene del servidor de esta sesión
            AppHelper.callAfter(self.on_ui, ev)

    @objc.python_method
    def on_ui(self, ev: dict) -> None:
        kind = ev.get("type")
        if kind in ("click", "move"):
            self.overlay.move_to(ev["x"], ev["y"])
            if kind == "click":
                self.overlay.ripple(ev["x"], ev["y"])
        elif kind == "key":
            self.last_agent_key = time.monotonic()
            self.set_state("acting", f"Pulsando {ev.get('text', '')}")
        elif kind == "status":
            self.last_agent_key = time.monotonic()
            self.set_state("acting", ev.get("text", ""))
        elif kind == "error":
            self.set_state("error", ev.get("text", ""))

    # ---- voz ----------------------------------------------------------------------------

    @objc.python_method
    def load_voice(self) -> None:
        from .voice import Voice, is_downloaded

        self.voice_status = tr("Preparando la voz…")
        try:
            voice = Voice(model=self.settings["whisper_model"], language=self.settings["language"] or None)
            first_time = not is_downloaded(voice.model)
            if first_time:
                AppHelper.callAfter(self.voice_progress, 0, 0)

            def progress(got, total):
                AppHelper.callAfter(self.voice_progress, got, total)

            def loading():
                self.voice_status = tr("Cargando el modelo de voz…")
                AppHelper.callAfter(self.voice_message, tr("Cargando el modelo de voz…"), None)

            voice.warm_up(on_progress=progress, on_loading=loading)
            if self.settings["dictation"]:
                self.voice = voice
            self.voice_status = None
            AppHelper.callAfter(self.voice_ready, first_time)
        except Exception as exc:  # sin voz, la app funciona igual
            self.voice_status = None
            AppHelper.callAfter(self.voice_message, None, None)
            AppHelper.callAfter(self.set_state, "error", tr("Voz desactivada: {e}", e=exc))

    @objc.python_method
    def voice_progress(self, got: int, total: int) -> None:
        if total:
            pct = 100 * got // total
            text = tr("Descargando el modelo de voz: {pct} % ({got} de {total} GB)", pct=pct, got=gb(got), total=gb(total))
            self.voice_status = tr("La voz se está descargando ({pct} %). Mientras, puedes escribir.", pct=pct)
        else:
            text, pct = tr("Descargando el modelo de voz (solo la primera vez)…"), 0
            self.voice_status = tr("La voz se está descargando. Mientras, puedes escribir.")
        self.voice_message(text, pct / 100)

    @objc.python_method
    def voice_message(self, text: str | None, fraction: float | None) -> None:
        """Muestra en la barra y en el menú qué está preparando la voz."""
        self.voice_menu_item.setHidden_(text is None)
        if text:
            self.voice_menu_item.setTitle_(text)
        self.progress_track.setHidden_(fraction is None)
        if fraction is not None:
            CATransaction.begin()
            CATransaction.setAnimationDuration_(0.4)
            self.progress_fill.setFrame_(((0, 0), (max(3, self.progress_width * fraction), 3)))
            CATransaction.commit()
            self.mic.setEnabled_(False)
            if not self.panel.isVisible():  # que se vea lo que está pasando
                self.togglePanel_(None)
        if not self.session.busy and text:
            self.set_state("idle", text)

    # ---- micrófono siempre abierto ------------------------------------------------------

    @objc.python_method
    def update_handsfree(self) -> None:
        """Arranca o para la escucha continua según los ajustes."""
        want = (self.settings["dictation"] and self.settings["listen_mode"] == "always"
                and self.voice is not None and not self.handsfree_muted)
        if want and self.handsfree is None:
            from .voice import HandsFree
            self.handsfree = HandsFree(
                self.voice,
                on_text=lambda text: AppHelper.callAfter(self.handsfree_text, text),
                on_state=lambda state: AppHelper.callAfter(self.handsfree_state, state),
                paused=lambda: self.speaker.audible or self.listening)
            try:
                self.handsfree.start()
            except Exception as exc:
                self.handsfree = None
                self.set_state("error", tr("No puedo usar el micrófono: {e}", e=exc))
                return
        elif not want and self.handsfree is not None:
            self.handsfree.stop()
            self.handsfree = None
        self.update_mic_button()
        if not self.session.busy and not self.listening:
            self.set_state("idle")

    @objc.python_method
    def update_mic_button(self) -> None:
        if self.listening:
            return
        if self.settings["listen_mode"] == "always" and self.settings["dictation"]:
            on = self.handsfree is not None
            self.style_button(self.mic, "mic.fill" if on else "mic.slash",
                              bg=ACCENT if on else (1, 1, 1), bg_alpha=0.85 if on else 0.08,
                              fg=NSColor.whiteColor() if on else NSColor.colorWithWhite_alpha_(1, 0.4))
            self.mic.setToolTip_(tr("Micrófono abierto. Pulsa para silenciarlo.") if on
                                 else tr("Micrófono silenciado. Pulsa para volver a escuchar."))
        else:
            self.style_button(self.mic, "mic")
            self.mic.setToolTip_(tr("Hablar (o mantén pulsada la tecla para hablar)"))

    @objc.python_method
    def handsfree_state(self, state: str) -> None:
        if self.listening:
            return
        if state == "speech":
            self.speaker.shut_up()
            self.orb.set_state("listening")
            if not self.session.busy:
                self.set_state("listening", tr("Te escucho…"))
        elif state == "transcribing":
            if not self.session.busy:
                self.set_state("thinking", tr("Transcribiendo…"))
        else:
            self.set_state("acting" if self.session.busy else "idle",
                           None if self.session.busy else "")

    @objc.python_method
    def handsfree_text(self, text: str) -> None:
        from .voice import strip_wake_word

        if self.settings["wake_word"] and time.monotonic() > self.wake_until:
            rest = strip_wake_word(text)
            if rest is None:
                return  # no iba dirigido a Orbe
            if not rest:
                self.wake_until = time.monotonic() + 8  # «Orbe» a secas: la siguiente frase cuenta
                self.set_state("listening", tr("Dime."))
                return
            text = rest
        self.wake_until = 0.0
        import re
        if self.session.busy and re.fullmatch(r"(?i)\W*(para|párate|detente|stop|cancela|cancel|basta|quieto|halt|enough)\W*", text):
            self.stop_agent()
            return
        self.after_transcription(text)

    @objc.python_method
    def voice_ready(self, first_time: bool) -> None:
        self.voice_message(None, None)
        self.mic.setEnabled_(True)
        self.update_handsfree()
        if not self.session.busy:
            hint = (tr("Di «Orbe, …» y lo que quieras.") if self.settings["wake_word"] else tr("Habla cuando quieras.")) \
                if self.settings["listen_mode"] == "always" else \
                tr("Mantén {key} para hablar.", key=ptt_label(self.settings["ptt_key"]))
            self.set_state("idle", tr("La voz está lista.") + " " + hint if first_time else "")
        if first_time:
            AppHelper.callLater(5, self.clear_ready_message)

    @objc.python_method
    def clear_ready_message(self) -> None:
        if not self.session.busy and not self.listening and self.status.stringValue().startswith(tr("La voz está lista.")):
            self.set_state("idle", "")

    def micClicked_(self, sender):
        if self.settings["listen_mode"] == "always" and self.settings["dictation"] and not self.listening:
            self.handsfree_muted = self.handsfree is not None
            self.update_handsfree()
            return
        if self.listening:
            self.stop_listening()
        else:
            self.start_listening()

    @objc.python_method
    def start_listening(self) -> None:
        self.speaker.shut_up()  # al pulsar para hablar, la IA se calla
        if self.voice is None or self.listening:
            if self.voice is None:
                if not self.settings["dictation"]:
                    self.set_state("error", tr("El dictado está desactivado en Ajustes → Voz."))
                else:
                    self.set_state("idle", self.voice_status or tr("La voz aún no está lista."))
            return
        try:
            self.voice.start()
        except Exception as exc:
            self.set_state("error", tr("No puedo usar el micrófono: {e}", e=exc))
            return
        self.listening = True
        self.style_button(self.mic, "mic.fill", bg=(1.0, 0.23, 0.3), bg_alpha=0.95, fg=NSColor.whiteColor())
        self.set_state("listening", tr("Escuchando…"))

    @objc.python_method
    def stop_listening(self) -> None:
        if not self.listening:
            return
        self.listening = False
        self.style_button(self.mic, "mic")
        self.update_mic_button()
        self.set_state("thinking", tr("Transcribiendo…"))

        def work():
            try:
                text = self.voice.stop()
            except Exception as exc:
                text = ""
                AppHelper.callAfter(self.set_state, "error", tr("Error de voz: {e}", e=exc))
            AppHelper.callAfter(self.after_transcription, text)

        threading.Thread(target=work, daemon=True).start()

    @objc.python_method
    def after_transcription(self, text: str) -> None:
        if not text:
            if not self.session.busy:
                self.set_state("idle", tr("No te he oído."))
            return
        self.send(text)

    # ---- atajos globales ----------------------------------------------------------------

    @objc.python_method
    def install_hotkeys(self) -> None:
        mask = NSEventMaskFlagsChanged | NSEventMaskKeyDown

        def handle(event):
            try:
                ptt = PTT_KEYCODES[self.settings["ptt_key"]]
                if event.type() == 12 and event.keyCode() == ptt:  # flagsChanged
                    flag = {61: NSEventModifierFlagOption, 54: NSEventModifierFlagCommand,
                            62: NSEventModifierFlagControl}[ptt]
                    if event.modifierFlags() & flag:
                        self.start_listening()
                    else:
                        self.stop_listening()
                elif event.type() == 10 and event.keyCode() == ESC_KEYCODE:  # keyDown
                    now = time.monotonic()
                    if now - self.last_agent_key > 1.0:  # no confundir un Esc del propio agente
                        if now - self.last_esc < 0.6:
                            self.stop_agent()
                        self.last_esc = now
            except Exception:
                pass

        NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(mask, handle)

        def local(event):
            handle(event)
            return event

        NSEvent.addLocalMonitorForEventsMatchingMask_handler_(mask, local)

    # ---- permisos -----------------------------------------------------------------------

    @objc.python_method
    def check_permissions(self) -> None:
        """La primera vez, o si falta un permiso imprescindible, abre la bienvenida."""
        if self.settings["onboarded"] and permissions.all_required_granted():
            return
        self.onboarding = OnboardingController.alloc().initWithQuit_onDone_(
            lambda: self.quit_(None), lambda: self.onboarding_done())
        self.onboarding.show()

    @objc.python_method
    def onboarding_done(self) -> None:
        self.settings.set("onboarded", True)
        missing = [name for key, name, _, required in permissions.PERMISSIONS
                   if required and permissions.status()[key] != "ok"]
        if missing:
            self.set_state("error", tr("Falta {x}. Lo tienes en Ajustes → Permisos.", x=tr(" y ").join(tr(m) for m in missing)))


_controller = None


def main() -> None:
    p = argparse.ArgumentParser(prog="orbe", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model", help="opus, sonnet, haiku… (por defecto, el de tu Claude Code)")
    p.add_argument("--confirm", choices=["auto", "keyboard", "all"], default=None,
                   help="auto: solo pregunta ante acciones peligrosas (cmd+q, borrar…)")
    p.add_argument("--no-voice", action="store_true", help="Sin dictado esta vez (no carga Whisper).")
    speak = p.add_mutually_exclusive_group()
    speak.add_argument("--speak", dest="speak", action="store_true", default=None,
                       help="Leer las respuestas en voz alta (se recuerda; también con el botón del altavoz).")
    speak.add_argument("--mute", dest="speak", action="store_false",
                       help="No leer las respuestas en voz alta (se recuerda).")
    args = p.parse_args()

    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    global _controller
    _controller = Controller.alloc().initWithArgs_(args)  # referencia viva mientras dure la app
    controller = _controller
    # Si alguien mata la app (kill), cerramos también Claude Code para no dejar procesos sueltos.
    # (MachSignals entrega la señal dentro del bucle de eventos de macOS; signal.signal no llegaría.)
    MachSignals.signal(signal.SIGTERM, lambda *_: controller.quit_(None))
    try:
        AppHelper.runEventLoop(installInterrupt=True)
    finally:
        controller.shutdown()


if __name__ == "__main__":
    main()
