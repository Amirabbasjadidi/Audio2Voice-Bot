"""Translations: one JSON file per language in bot/locales, en.json is the source of truth."""
from __future__ import annotations

import json
from pathlib import Path

LOCALES_DIR = Path(__file__).parent / "locales"
DEFAULT_LANG = "en"

LANGUAGES: dict[str, dict[str, str]] = {
    p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(LOCALES_DIR.glob("*.json"))
}

# Button labels, in keyboard order.
LANGUAGE_NAMES: dict[str, str] = {
    "fa": "🇮🇷فارسی", "en": "English🇺🇸", "es": "Español🇪🇦", "ru": "Русский🇷🇺",
    "zh": "中文🇨🇳", "ar": "العربية🇸🇦", "de": "Deutsch🇩🇪", "it": "Italiano🇮🇹",
    "tr": "Türkçe🇹🇷", "fr": "Français🇫🇷", "ja": "日本語🇯🇵", "ko": "한국어🇰🇷",
    "hi": "हिंदी🇮🇳", "pt": "Português🇵🇹", "hu": "Magyar🇭🇺", "ro": "Română🇷🇴",
    "nl": "Nederlands🇳🇱", "sv": "Svenska🇸🇪",
}


def t(lang: str | None, key: str, **kwargs: object) -> str:
    """Translate `key`, falling back to English for unknown languages and missing keys."""
    text = LANGUAGES.get(lang or DEFAULT_LANG, {}).get(key) or LANGUAGES[DEFAULT_LANG].get(key, key)
    return text.format(**kwargs) if kwargs else text


def resolve_lang(stored: str | None, telegram_code: str | None) -> str:
    if stored in LANGUAGES:
        return stored
    code = (telegram_code or "").split("-")[0].lower()
    return code if code in LANGUAGES else DEFAULT_LANG
