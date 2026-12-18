"""Ajustes de Orbe: un JSON en ~/Library/Application Support/Orbe/settings.json.

La ventana de Ajustes los escribe y la app los lee. Los valores vacíos significan "lo que
decida Claude Code" o "lo del sistema".
"""

from __future__ import annotations

import json
import os

from .i18n import tr

SETTINGS_DIR = os.path.expanduser("~/Library/Application Support/Orbe")
SETTINGS_PATH = os.path.join(SETTINGS_DIR, "settings.json")

DEFAULTS: dict = {
    # General
    "show_bar_on_start": True,
    "ui_language": "",               # vacío: el del sistema; en | es
    "onboarded": False,              # ¿ya se mostró la bienvenida con los permisos?
    "ptt_key": "right_option",       # right_option | right_command | right_control
    "confirm": "auto",               # auto | keyboard | all
    "keep_cursor": True,
    # Claude
    "claude_path": "",               # vacío: buscarlo automáticamente
    "model": "",                     # vacío: el de Claude Code; opus | sonnet | haiku
    "effort": "",                    # vacío: el de Claude Code; low | medium | high | xhigh | max
    "extra_instructions": "",
    # Voz
    "dictation": True,
    "listen_mode": "ptt",            # ptt: mantener una tecla | always: micrófono siempre abierto
    "wake_word": True,               # en modo always, solo hace caso si empiezas con «Orbe»
    "language": "es",                # es | en | "" (automático)
    "whisper_model": "mlx-community/whisper-large-v3-turbo",
    "speak": True,
    "say_voice": "",                 # vacío: la voz del sistema
    "say_rate": 0,                   # 0: velocidad del sistema; si no, palabras por minuto
}

PTT_KEYCODES = {"right_option": 61, "right_command": 54, "right_control": 62}
PTT_LABELS = {"right_option": "⌥ derecha", "right_command": "⌘ derecha", "right_control": "⌃ derecha"}


def ptt_label(key: str) -> str:
    return tr(PTT_LABELS[key])


class Settings:
    def __init__(self) -> None:
        self.values = dict(DEFAULTS)
        try:
            with open(SETTINGS_PATH) as f:
                stored = json.load(f)
            self.values.update({k: v for k, v in stored.items() if k in DEFAULTS})
        except (OSError, json.JSONDecodeError):
            stored = {}
        if "language" not in stored:  # el dictado, en el idioma de la app
            from .i18n import language
            self.values["language"] = language()

    def __getitem__(self, key: str):
        return self.values[key]

    def get(self, key: str, default=None):
        return self.values.get(key, default)

    def set(self, key: str, value) -> None:
        self.values[key] = value
        self.save()

    def save(self) -> None:
        os.makedirs(SETTINGS_DIR, exist_ok=True)
        tmp = SETTINGS_PATH + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.values, f, indent=2, ensure_ascii=False)
        os.replace(tmp, SETTINGS_PATH)
