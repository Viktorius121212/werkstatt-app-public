"""Kennzeichen einheitlich schreiben und die Laenderliste (D, A, CH ...)."""

import re

LAENDER = {"D": "Deutschland", "A": "Österreich", "CH": "Schweiz", "NL": "Niederlande",
           "B": "Belgien", "L": "Luxemburg", "F": "Frankreich", "DK": "Dänemark", "PL": "Polen",
           "CZ": "Tschechien", "I": "Italien", "E": "Spanien", "GB": "Großbritannien",
           "TR": "Türkei", "RO": "Rumänien", "BG": "Bulgarien", "UA": "Ukraine", "LT": "Litauen"}


def kennzeichen_schoen(text: str, land: str = "D") -> str:
    """Kennzeichen einheitlich schreiben, sonst so lassen, wie getippt.

    'ver-vq12' -> 'VER-VQ 12', 'ol ab  123' -> 'OL AB 123'.
    Bei deutschen Kennzeichen kommt vor die Zahlen am Ende ein Leerzeichen.
    Wo der Ortsteil aufhoert, wissen wir nicht (keine Ortsliste) - das bleibt wie getippt.
    """
    text = re.sub(r"\s+", " ", (text or "").strip().upper())
    text = re.sub(r"\s*-\s*", "-", text)  # 'VER - VQ' -> 'VER-VQ'
    if land == "D":
        text = re.sub(r"(?<=[A-ZÄÖÜ])\s?(\d{1,4}[EH]?)$", r" \1", text)  # 'VQ12' -> 'VQ 12'
    return text


def land_pruefen(land: str) -> str:
    land = (land or "D").strip().upper()
    return land if land in LAENDER else "D"
