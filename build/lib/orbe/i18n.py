"""Idioma de la interfaz: inglés o español. Los textos se escriben en español en el código y
tr() los traduce al inglés con la tabla EN (en orbe/i18n_en.py)."""

from __future__ import annotations

import json
import os

_LANG: str | None = None


def system_language() -> str:
    try:
        from Foundation import NSLocale
        preferred = NSLocale.preferredLanguages()
        if preferred and str(preferred[0]).lower().startswith("es"):
            return "es"
    except Exception:
        pass
    return "en"


def language() -> str:
    """«es» o «en»: el ajuste ui_language, o el idioma del sistema si está vacío."""
    global _LANG
    if _LANG is None:
        choice = ""
        try:
            from .settings import SETTINGS_PATH
            with open(SETTINGS_PATH) as f:
                choice = json.load(f).get("ui_language", "")
        except (OSError, ValueError):
            pass
        _LANG = os.environ.get("ORBE_LANG") or choice or system_language()
        if _LANG not in ("es", "en"):
            _LANG = "en"
    return _LANG


def tr(text: str, **values) -> str:
    """Traduce un texto escrito en español y rellena sus {huecos}."""
    if language() == "en":
        from .i18n_en import EN
        text = EN.get(text, text)
    return text.format(**values) if values else text
