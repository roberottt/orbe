"""La ventana de Ajustes de Orbe: General, Claude, Voz, Permisos y Acerca de.

Ventana nativa de AppKit con pestañas en la barra de herramientas, como los Ajustes de las apps
de Apple. Cada cambio se guarda al momento y se aplica sin reiniciar la app.
"""

from __future__ import annotations

import json
import os
import plistlib
import stat
import subprocess
import tempfile
import threading
from typing import Callable

import objc
import Quartz
from AppKit import (
    NSAlert,
    NSAlertFirstButtonReturn,
    NSApp,
    NSButton,
    NSColor,
    NSFont,
    NSGridCell,
    NSGridView,
    NSImage,
    NSImageView,
    NSLayoutConstraint,
    NSLineBreakByWordWrapping,
    NSPopUpButton,
    NSSlider,
    NSStackView,
    NSTabViewController,
    NSTabViewItem,
    NSTextField,
    NSTimer,
    NSUserInterfaceLayoutOrientationVertical,
    NSView,
    NSViewController,
    NSWindow,
    NSWorkspace,
)
from Foundation import NSObject, NSURL
from PyObjCTools import AppHelper

from .i18n import tr
from .settings import PTT_LABELS, Settings
from .voice import Speaker

VERSION = "0.2.0"
LAUNCH_AGENT = os.path.expanduser("~/Library/LaunchAgents/local.orbe.app.plist")
NSTabViewControllerTabStyleToolbar = 2
NSWindowToolbarStylePreference = 2
NSGridCellPlacementTrailing = 3
NSStackViewGravityLeading = 1

WHISPER_MODELS = [
    (tr("Turbo: el más preciso (~1,6 GB)"), "mlx-community/whisper-large-v3-turbo"),
    (tr("Small: más rápido y ligero (~0,5 GB)"), "mlx-community/whisper-small-mlx"),
]
NOVELTY_VOICES = {"Albert", "Bad News", "Bahh", "Bells", "Boing", "Bubbles", "Cellos", "Good News",
                  "Jester", "Organ", "Superstar", "Trinoids", "Whisper", "Wobble", "Zarvox", "Junior",
                  "Ralph", "Kathy", "Fred"}


def app_path() -> str | None:
    """La ruta de Orbe.app si la app se abrió como app (la pone el lanzador)."""
    exe = os.environ.get("ORBE_APP_EXECUTABLE")
    if exe and ".app/" in exe:
        return exe[: exe.index(".app/") + 4]
    return None


def run(cmd: list[str], timeout: float = 15) -> subprocess.CompletedProcess | None:
    from .claude_session import child_env
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=child_env())
    except (OSError, subprocess.TimeoutExpired):
        return None


# ---- piezas de interfaz ---------------------------------------------------------------

def label(text: str, secondary: bool = False, size: float = 13, wrap_width: float | None = None):
    field = NSTextField.labelWithString_(text)
    field.setFont_(NSFont.systemFontOfSize_(size))
    if secondary:
        field.setTextColor_(NSColor.secondaryLabelColor())
    if wrap_width:
        field.setLineBreakMode_(NSLineBreakByWordWrapping)
        field.setPreferredMaxLayoutWidth_(wrap_width)
        field.setMaximumNumberOfLines_(0)
    return field


def symbol(name: str, size: float = 15):
    from AppKit import NSImageSymbolConfiguration
    image = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
    return image.imageWithSymbolConfiguration_(NSImageSymbolConfiguration.configurationWithPointSize_weight_(size, 0))


def stack(views, spacing: float = 6, vertical: bool = False, gravity=None):
    s = NSStackView.stackViewWithViews_(views)
    s.setSpacing_(spacing)
    if vertical:
        s.setOrientation_(NSUserInterfaceLayoutOrientationVertical)
        s.setAlignment_(1)  # leading
    return s


def form(rows: list[tuple[str, object]]):
    """Formulario de dos columnas: etiqueta a la derecha, control a la izquierda."""
    grid_rows = []
    for title, control in rows:
        left = label(title) if title else NSGridCell.emptyContentView()
        grid_rows.append([left, control])
    grid = NSGridView.gridViewWithViews_(grid_rows)
    grid.setRowSpacing_(12)
    grid.setColumnSpacing_(12)
    grid.columnAtIndex_(0).setXPlacement_(NSGridCellPlacementTrailing)
    for i in range(grid.numberOfRows()):
        grid.rowAtIndex_(i).setYPlacement_(4)  # centrado... salvo los textos largos (ver abajo)
    return grid


def page(content, width: float = 560) -> NSViewController:
    view = NSView.alloc().initWithFrame_(((0, 0), (width, 100)))
    content.setTranslatesAutoresizingMaskIntoConstraints_(False)
    view.addSubview_(content)
    NSLayoutConstraint.activateConstraints_([
        content.topAnchor().constraintEqualToAnchor_constant_(view.topAnchor(), 24),
        content.bottomAnchor().constraintEqualToAnchor_constant_(view.bottomAnchor(), -24),
        content.centerXAnchor().constraintEqualToAnchor_(view.centerXAnchor()),
        view.widthAnchor().constraintEqualToConstant_(width),
        content.leadingAnchor().constraintGreaterThanOrEqualToAnchor_constant_(view.leadingAnchor(), 24),
    ])
    vc = NSViewController.alloc().init()
    vc.setView_(view)
    view.layoutSubtreeIfNeeded()
    vc.setPreferredContentSize_(view.fittingSize())
    return vc


class SettingsWindowController(NSObject):
    def initWithSettings_onChange_(self, settings: Settings, on_change: Callable[[str], None]):
        self = objc.super(SettingsWindowController, self).init()
        if self is None:
            return None
        self.settings = settings
        self.on_change = on_change
        self.window = None
        self.timer = None
        return self

    # ---- ventana ------------------------------------------------------------------------

    def show(self) -> None:
        if self.window is None:
            self.build()
        NSApp.activateIgnoringOtherApps_(True)
        self.window.center() if not self.window.isVisible() else None
        self.window.makeKeyAndOrderFront_(None)
        self.refresh_claude()
        self.refresh_permissions()
        if self.timer is None:
            self.timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                1.5, self, "tick:", None, True)

    def tick_(self, timer):
        if self.window is None or not self.window.isVisible():
            timer.invalidate()
            self.timer = None
            return
        self.refresh_permissions()

    @objc.python_method
    def build(self) -> None:
        tabs = NSTabViewController.alloc().init()
        tabs.setTabStyle_(NSTabViewControllerTabStyleToolbar)
        for title, icon, vc in [
            ("General", "gearshape", self.general_page()),
            ("Claude", "sparkles", self.claude_page()),
            (tr("Voz"), "waveform", self.voice_page()),
            (tr("Permisos"), "hand.raised", self.permissions_page()),
            (tr("Acerca de"), "info.circle", self.about_page()),
        ]:
            vc.setTitle_(title)  # la ventana toma el título de la pestaña, como en las apps de Apple
            item = NSTabViewItem.tabViewItemWithViewController_(vc)
            item.setLabel_(title)
            item.setImage_(symbol(icon))
            tabs.addTabViewItem_(item)
        w = NSWindow.windowWithContentViewController_(tabs)
        w.setTitle_(tr("Ajustes de Orbe"))
        w.setToolbarStyle_(NSWindowToolbarStylePreference)
        w.setReleasedWhenClosed_(False)
        w.setStyleMask_(w.styleMask() & ~(1 << 3))  # sin redimensionar
        self.tabs = tabs
        self.window = w

    # ---- controles genéricos ------------------------------------------------------------

    @objc.python_method
    def checkbox(self, title: str, key: str):
        b = NSButton.checkboxWithTitle_target_action_(title, self, "changed:")
        b.setIdentifier_(key)
        b.setState_(1 if self.settings[key] else 0)
        return b

    @objc.python_method
    def popup(self, key: str, options: list[tuple[str, object]]):
        p = NSPopUpButton.alloc().initWithFrame_pullsDown_(((0, 0), (300, 26)), False)
        for title, value in options:
            p.addItemWithTitle_(title)
            p.lastItem().setRepresentedObject_(value)
            if value == self.settings[key]:
                p.selectItem_(p.lastItem())
        p.setIdentifier_(key)
        p.setTarget_(self)
        p.setAction_("changed:")
        return p

    @objc.python_method
    def button(self, title: str, action: str):
        b = NSButton.buttonWithTitle_target_action_(title, self, action)
        b.setBezelStyle_(1)
        return b

    def changed_(self, sender):
        key = str(sender.identifier())
        if isinstance(sender, NSPopUpButton):
            value = sender.selectedItem().representedObject()
        elif isinstance(sender, NSSlider):
            value = int(sender.intValue())
            value = 0 if value <= 120 else value  # el tope izquierdo es "la del sistema"
        elif isinstance(sender, NSButton):
            value = bool(sender.state())
        else:
            value = str(sender.stringValue())
        if key == "launch_at_login":
            self.set_launch_at_login(value)
            return
        self.settings.set(key, value)
        self.on_change(key)

    # ---- General ------------------------------------------------------------------------

    @objc.python_method
    def general_page(self):
        login = NSButton.checkboxWithTitle_target_action_(tr("Abrir Orbe al iniciar sesión"), self, "changed:")
        login.setIdentifier_("launch_at_login")
        login.setState_(1 if os.path.exists(LAUNCH_AGENT) else 0)
        if app_path() is None:
            login.setEnabled_(False)
            login.setToolTip_(tr("Disponible al usar Orbe.app"))
        return page(form([
            (tr("Inicio:"), stack([login, self.checkbox(tr("Mostrar la barra al abrir"), "show_bar_on_start")],
                              vertical=True)),
            (tr("Tecla para hablar:"), self.popup("ptt_key", [(tr("Mantener {key}", key=tr(v)), k) for k, v in PTT_LABELS.items()])),
            (tr("Pedir permiso antes de:"), self.popup("confirm", [
                (tr("Solo acciones peligrosas"), "auto"),
                (tr("Escribir o pulsar teclas"), "keyboard"),
                (tr("Cualquier clic o tecla"), "all")])),
            (tr("Puntero:"), self.checkbox(tr("Devolver mi puntero a su sitio tras cada clic"), "keep_cursor")),
            (tr("Idioma de la app:"), stack([self.popup("ui_language", [(tr("El del sistema"), ""), ("English", "en"),
                                                                       ("Español", "es")]),
                                             label(tr("Se aplica al reiniciar Orbe."), secondary=True, size=11.5)])),
            ("", label(tr("Para parar al agente: Esc dos veces, el botón de parar o el ratón en la "
                       "esquina superior izquierda."), secondary=True, size=11.5, wrap_width=330)),
        ]))

    @objc.python_method
    def set_launch_at_login(self, enabled: bool) -> None:
        path = app_path()
        if enabled and path:
            os.makedirs(os.path.dirname(LAUNCH_AGENT), exist_ok=True)
            with open(LAUNCH_AGENT, "wb") as f:
                plistlib.dump({"Label": "local.orbe.app", "ProgramArguments": ["/usr/bin/open", "-a", path],
                               "RunAtLoad": True}, f)
        elif os.path.exists(LAUNCH_AGENT):
            os.unlink(LAUNCH_AGENT)

    # ---- Claude -------------------------------------------------------------------------

    @objc.python_method
    def claude_page(self):
        self.account = label(tr("Comprobando…"), secondary=True, wrap_width=330)
        self.login_button = self.button(tr("Iniciar sesión…"), "login:")
        self.logout_button = self.button(tr("Cerrar sesión"), "logout:")
        self.cli = label("", secondary=True, size=11.5, wrap_width=330)
        self.claude_path = NSTextField.textFieldWithString_(self.settings["claude_path"])
        self.claude_path.setPlaceholderString_(tr("Automática"))
        self.claude_path.setIdentifier_("claude_path")
        self.claude_path.setTarget_(self)
        self.claude_path.setAction_("changed:")
        self.claude_path.widthAnchor().constraintEqualToConstant_(300).setActive_(True)

        self.instructions = NSTextField.textFieldWithString_(self.settings["extra_instructions"])
        self.instructions.setPlaceholderString_(tr("Por ejemplo: «Usa siempre Safari», «Respóndeme de tú»…"))
        self.instructions.setIdentifier_("extra_instructions")
        self.instructions.setTarget_(self)
        self.instructions.setAction_("changed:")
        self.instructions.cell().setWraps_(True)
        self.instructions.cell().setScrollable_(False)
        self.instructions.cell().setSendsActionOnEndEditing_(True)
        self.instructions.widthAnchor().constraintEqualToConstant_(300).setActive_(True)
        self.instructions.heightAnchor().constraintEqualToConstant_(64).setActive_(True)

        self.mcp_state = label("", secondary=True, size=11.5, wrap_width=330)
        self.mcp_button = self.button(tr("Añadir a mi Claude Code"), "toggleMcp:")

        return page(form([
            (tr("Cuenta:"), stack([self.account, stack([self.login_button, self.logout_button])],
                              vertical=True)),
            (tr("Modelo:"), self.popup("model", [(tr("El de Claude Code"), ""), (tr("Opus: el más capaz"), "opus"),
                                             (tr("Sonnet: equilibrado"), "sonnet"),
                                             (tr("Haiku: el más rápido"), "haiku")])),
            (tr("Esfuerzo:"), self.popup("effort", [(tr("El de Claude Code"), ""), (tr("Bajo: más rápido"), "low"),
                                                (tr("Medio"), "medium"), (tr("Alto"), "high"),
                                                (tr("Muy alto"), "xhigh"), (tr("Máximo"), "max")])),
            (tr("Instrucciones:"), self.instructions),
            (tr("Claude Code:"), stack([self.claude_path, self.cli], vertical=True)),
            (tr("Tu Claude Code:"), stack([self.mcp_button, self.mcp_state], vertical=True)),
        ]))

    @objc.python_method
    def refresh_claude(self) -> None:
        def work():
            from .claude_session import find_claude
            claude = find_claude(self.settings["claude_path"])
            if claude is None:
                AppHelper.callAfter(self.show_claude, None, None, None, False)
                return
            version = run([claude, "--version"])
            status = run([claude, "auth", "status", "--json"])
            mcp = run([claude, "mcp", "get", "orbe"], timeout=20)
            try:
                info = json.loads(status.stdout) if status and status.stdout else {}
            except json.JSONDecodeError:
                info = {}
            AppHelper.callAfter(self.show_claude, claude, (version.stdout.strip() if version else ""),
                                info, bool(mcp and mcp.returncode == 0))
        threading.Thread(target=work, daemon=True).start()

    @objc.python_method
    def show_claude(self, claude, version, info, mcp_registered) -> None:
        if claude is None:
            self.account.setStringValue_(tr("No encuentro Claude Code en este Mac."))
            self.cli.setStringValue_(tr("Instálalo desde claude.com/claude-code o indica su ruta arriba."))
            self.login_button.setEnabled_(False)
            self.logout_button.setEnabled_(False)
            self.mcp_button.setEnabled_(False)
            return
        if os.environ.get("ORBE_PREVIEW") == "1":  # capturas para publicar: sin datos personales
            info = dict(info, email="you@example.com")
        self.cli.setStringValue_(f"{claude.replace(os.path.expanduser('~'), '~', 1)}\n{version}")
        logged = bool(info.get("loggedIn"))
        if logged:
            plan = {"pro": "Pro", "max": "Max", "ultra": "Ultra", "team": "Team",
                    "enterprise": "Enterprise"}.get(str(info.get("subscriptionType", "")).lower(), "")
            who = info.get("email") or info.get("orgName") or tr("tu cuenta")
            method = tr(" · plan {plan}", plan=plan) if plan else (" · API" if info.get("authMethod") != "claude.ai" else "")
            self.account.setStringValue_(tr("Conectado como {who}{plan}", who=who, plan=method))
            self.account.setTextColor_(NSColor.labelColor())
        else:
            self.account.setStringValue_(tr("No has iniciado sesión."))
            self.account.setTextColor_(NSColor.systemOrangeColor())
        self.login_button.setEnabled_(True)
        self.login_button.setTitle_(tr("Cambiar de cuenta…") if logged else tr("Iniciar sesión…"))
        self.logout_button.setHidden_(not logged)
        self.mcp_registered = mcp_registered
        self.mcp_button.setEnabled_(True)
        self.mcp_button.setTitle_(tr("Quitar de mi Claude Code") if mcp_registered else tr("Añadir a mi Claude Code"))
        self.mcp_state.setStringValue_(
            tr("Las herramientas de Orbe están en tu Claude Code de siempre: pídele «usa Orbe para…».")
            if mcp_registered else
            tr("Opcional: usa las herramientas de Orbe también desde tus sesiones normales de Claude Code."))

    def login_(self, sender):
        from .claude_session import find_claude
        claude = find_claude(self.settings["claude_path"])
        if not claude:
            return
        # Un .command abre Terminal y lanza el inicio de sesión oficial de Claude Code.
        fd, path = tempfile.mkstemp(prefix="orbe-login-", suffix=".command")
        with os.fdopen(fd, "w") as f:
            f.write(f'#!/bin/zsh\nclear\necho "{tr("Inicia sesión en Claude Code para usar Orbe.")}"\n'
                    f'"{claude}" auth login\necho\necho "{tr("Listo. Ya puedes cerrar esta ventana.")}"\n')
        os.chmod(path, stat.S_IRWXU)
        subprocess.Popen(["open", "-a", "Terminal", path])

    def logout_(self, sender):
        alert = NSAlert.alloc().init()
        alert.setMessageText_(tr("¿Cerrar la sesión de Claude Code?"))
        alert.setInformativeText_(tr("También se cerrará en la terminal. Orbe no funcionará hasta que vuelvas a iniciarla."))
        alert.addButtonWithTitle_(tr("Cerrar sesión"))
        alert.addButtonWithTitle_(tr("Cancelar"))
        if alert.runModal() != NSAlertFirstButtonReturn:
            return
        from .claude_session import find_claude
        claude = find_claude(self.settings["claude_path"])
        if claude:
            run([claude, "auth", "logout"])
        self.refresh_claude()

    def toggleMcp_(self, sender):
        import sys
        from .claude_session import find_claude
        claude = find_claude(self.settings["claude_path"])
        if not claude:
            return
        sender.setEnabled_(False)

        def work():
            if getattr(self, "mcp_registered", False):
                run([claude, "mcp", "remove", "--scope", "user", "orbe"])
            else:
                run([claude, "mcp", "add", "--scope", "user", "--transport", "stdio", "orbe", "--",
                     sys.executable, "-m", "orbe.mcp_server"])
            AppHelper.callAfter(self.refresh_claude)
        threading.Thread(target=work, daemon=True).start()

    # ---- Voz ----------------------------------------------------------------------------

    @objc.python_method
    def voice_page(self):
        voices = [(name, lang) for name, lang in Speaker.available_voices() if name not in NOVELTY_VOICES]
        voices.sort(key=lambda v: (not v[1].startswith("es"), v[1], v[0]))
        voice_options = [(tr("La del sistema"), "")] + [(f"{name} ({lang.replace('_', '-')})", name)
                                                     for name, lang in voices]
        rate = NSSlider.sliderWithValue_minValue_maxValue_target_action_(
            self.settings["say_rate"] or 120, 120, 320, self, "changed:")
        rate.setIdentifier_("say_rate")
        rate.setContinuous_(False)
        rate.widthAnchor().constraintEqualToConstant_(220).setActive_(True)
        rate_row = stack([label(tr("Sistema"), secondary=True, size=11), rate, label(tr("Rápida"), secondary=True, size=11)])
        return page(form([
            (tr("Dictado:"), self.checkbox(tr("Hablarle con la voz (Whisper, en tu Mac)"), "dictation")),
            (tr("Escuchar:"), self.popup("listen_mode", [
                (tr("Mientras mantengo la tecla para hablar"), "ptt"),
                (tr("Siempre (micrófono abierto)"), "always")])),
            ("", self.checkbox(tr("Con el micrófono abierto, solo si empiezo con «Orbe»"), "wake_word")),
            ("", label(tr("Por ejemplo: «Orbe, abre Notas». Evita que una conversación cerca del Mac "
                       "se convierta en órdenes. Mientras Orbe habla, no escucha."),
                       secondary=True, size=11.5, wrap_width=330)),
            (tr("Idioma:"), self.popup("language", [(tr("Español"), "es"), (tr("Inglés"), "en"), (tr("Detectar"), "")])),
            (tr("Reconocimiento:"), self.popup("whisper_model", WHISPER_MODELS)),
            ("", label(tr("El audio no sale de tu Mac. La primera vez se descarga el modelo."),
                       secondary=True, size=11.5, wrap_width=330)),
            (tr("Respuestas:"), self.checkbox(tr("Leer las respuestas en voz alta"), "speak")),
            (tr("Voz:"), stack([self.popup("say_voice", voice_options), self.button(tr("Probar"), "testVoice:")])),
            (tr("Velocidad:"), rate_row),
        ]))

    def testVoice_(self, sender):
        speaker = Speaker()
        speaker.voice = self.settings["say_voice"]
        speaker.rate = self.settings["say_rate"]
        speaker.say(tr("Hola, soy Orbe. Dime qué hago."))

    # ---- Permisos -----------------------------------------------------------------------

    @objc.python_method
    def permissions_page(self):
        self.perm_rows = {}
        rows = []
        for key, title, why in [
            ("accessibility", "Accesibilidad", "Para hacer clic, escribir y leer los botones de las apps."),
            ("screen", "Grabación de pantalla", "Para ver la pantalla."),
            ("microphone", "Micrófono", "Para hablarle. Solo si usas el dictado."),
        ]:
            dot = NSImageView.imageViewWithImage_(symbol("circle.fill", 10))
            state = label("", size=13)
            button = self.button(tr("Abrir Ajustes"), "openPermission:")
            button.setIdentifier_(key)
            desc = label(tr(why), secondary=True, size=11.5, wrap_width=260)
            rows.append((tr(title) + ":", stack([stack([dot, state, button], spacing=8), desc], vertical=True, spacing=2)))
            self.perm_rows[key] = (dot, state, button)
        host = app_path()
        note = (tr("Los permisos son para la app Orbe.") if host else
                tr("Estás usando Orbe desde la terminal: los permisos son para la app de terminal. "
                   "Con Orbe.app son para la propia app."))
        rows.append(("", label(note + tr(" Tras darlos, cierra Orbe y ábrela de nuevo."),
                               secondary=True, size=11.5, wrap_width=330)))
        return page(form(rows))

    @objc.python_method
    def permission_status(self) -> dict[str, str]:
        import ApplicationServices as AX
        status = {"accessibility": "ok" if AX.AXIsProcessTrusted() else "missing",
                  "screen": "ok" if Quartz.CGPreflightScreenCaptureAccess() else "missing"}
        try:
            from AVFoundation import AVCaptureDevice, AVMediaTypeAudio
            mic = AVCaptureDevice.authorizationStatusForMediaType_(AVMediaTypeAudio)
            status["microphone"] = {3: "ok", 0: "ask"}.get(mic, "missing")
        except ImportError:
            status["microphone"] = "unknown"
        return status

    @objc.python_method
    def refresh_permissions(self) -> None:
        if self.window is None:
            return
        for key, value in self.permission_status().items():
            dot, state, button = self.perm_rows[key]
            color, text, show = {
                "ok": (NSColor.systemGreenColor(), tr("Concedido"), False),
                "missing": (NSColor.systemRedColor(), tr("Falta"), True),
                "ask": (NSColor.systemOrangeColor(), tr("Sin pedir todavía"), True),
                "unknown": (NSColor.tertiaryLabelColor(), tr("Desconocido"), True),
            }[value]
            dot.setContentTintColor_(color)
            state.setStringValue_(text)
            button.setHidden_(not show)
            button.setTitle_(tr("Pedir permiso") if value == "ask" else tr("Abrir Ajustes"))

    def openPermission_(self, sender):
        key = str(sender.identifier())
        if key == "microphone" and self.permission_status()["microphone"] == "ask":
            from AVFoundation import AVCaptureDevice, AVMediaTypeAudio
            AVCaptureDevice.requestAccessForMediaType_completionHandler_(AVMediaTypeAudio, lambda granted: None)
            return
        if key == "accessibility":
            import ApplicationServices as AX
            AX.AXIsProcessTrustedWithOptions({AX.kAXTrustedCheckOptionPrompt: True})
        elif key == "screen":
            Quartz.CGRequestScreenCaptureAccess()
        pane = {"accessibility": "Privacy_Accessibility", "screen": "Privacy_ScreenCapture",
                "microphone": "Privacy_Microphone"}[key]
        NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(
            f"x-apple.systempreferences:com.apple.preference.security?{pane}"))

    # ---- Acerca de ----------------------------------------------------------------------

    @objc.python_method
    def about_page(self):
        from .icon import draw_icon as app_icon
        icon = NSImageView.imageViewWithImage_(app_icon(96))
        name = label("Orbe", size=22)
        name.setFont_(NSFont.boldSystemFontOfSize_(22))
        content = stack([
            icon, name, label(tr("Versión {v}", v=VERSION), secondary=True),
            label(tr("Un agente que maneja tu Mac mientras le hablas o le escribes. Usa Claude a "
                  "través de tu suscripción de Claude Code, y Whisper en local para la voz."),
                  secondary=True, wrap_width=380),
            self.button(tr("Abrir la carpeta del proyecto"), "openProject:"),
        ], vertical=True, spacing=8)
        content.setAlignment_(9)  # NSLayoutAttributeCenterX
        return page(content)

    def openProject_(self, sender):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        NSWorkspace.sharedWorkspace().openURL_(NSURL.fileURLWithPath_(root))
