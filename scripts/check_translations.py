"""Check that every locale has exactly the keys and {placeholders} of en.json, and no raw HTML.

Usage: python scripts/check_translations.py   (exit code 1 on any mismatch)
"""
from __future__ import annotations

import json
import re
import string
import sys
from pathlib import Path

LOCALES = Path(__file__).resolve().parent.parent / "bot" / "locales"


def placeholders(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def check() -> list[str]:
    files = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(LOCALES.glob("*.json"))}
    en = files["en"]
    problems: list[str] = []
    for lang, data in files.items():
        for key in sorted(set(en) - set(data)):
            problems.append(f"{lang}: missing key {key!r}")
        for key in sorted(set(data) - set(en)):
            problems.append(f"{lang}: extra key {key!r}")
        for key in sorted(set(en) & set(data)):
            text = data[key]
            if not isinstance(text, str) or not text.strip():
                problems.append(f"{lang}.{key}: empty or not a string")
                continue
            if placeholders(text) != placeholders(en[key]):
                problems.append(f"{lang}.{key}: placeholders {sorted(placeholders(text))} != en {sorted(placeholders(en[key]))}")
            if any(c in text for c in "<>&"):
                problems.append(f"{lang}.{key}: contains < > or & (messages are sent with parse_mode=HTML)")
            if lang != "en" and text == en[key] and any(ch.isalpha() for ch in re.sub(r"MP3|M4A|WAV|FLAC|GIF", "", text)):
                # warning only: words like "Video" or "Text" are legitimately the same in many languages
                print(f"warning: {lang}.{key} is identical to English: {text!r}")
    if len(files) != 18:
        problems.append(f"expected 18 languages, found {len(files)}: {sorted(files)}")
    return problems


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]  # Windows consoles default to cp1252
    issues = check()
    for line in issues:
        print(line)
    print(f"{len(issues)} problem(s)" if issues else "All translations OK")
    sys.exit(1 if issues else 0)
