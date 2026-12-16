"""
Baustein 4: Der Kundenlink.

Bild dazu: Der Link ist wie ein Schluessel mit einem sehr langen, zufaelligen
Bart. Wer ihn hat, kommt an genau EINEN Kostenvoranschlag, ohne Login.
Erraten kann man ihn praktisch nicht (32 zufaellige Zeichen).

Hier stehen nur kleine Hilfsfunktionen: Token erzeugen, Text fuer
WhatsApp/E-Mail bauen, WhatsApp-Link bauen.
"""

import os
import re
import secrets
from datetime import datetime, timezone
from urllib.parse import quote
from zoneinfo import ZoneInfo


ZEICHEN = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"


def token_erzeugen() -> str:
    """32 zufaellige Zeichen, nur Buchstaben und Ziffern, z. B. 'q3XkP9...'.

    Bewusst ohne - und _: WhatsApp & Co. erkennen Links sonst manchmal nicht bis
    zum Ende, und der Kunde landet bei "gibt es nicht".
    """
    return "".join(secrets.choice(ZEICHEN) for _ in range(32))


def basis_url(request) -> str:
    """Anfang aller Links, z. B. 'https://app.zorion.tech'.

    Auf dem Server steht das in der Umgebungsvariable BASIS_URL.
    Lokal nehmen wir einfach die Adresse, unter der die Seite gerade laeuft.
    """
    url = (os.getenv("BASIS_URL") or "").strip().strip('"').strip("'") or str(request.base_url)
    return url.strip().rstrip("/")


def kundenlink(request, token: str) -> str:
    return f"{basis_url(request)}/k/{token}"


def euro(cent: int) -> str:
    """5550 -> '55,50 €'"""
    return f"{cent / 100:.2f}".replace(".", ",") + " €"


def nachricht_an_kunden(kunde_name: str, kennzeichen: str, brutto_cent: int,
                        link: str, werkstatt_name: str) -> str:
    """Der Text fuer E-Mail und WhatsApp."""
    return (
        f"Guten Tag {kunde_name},\n\n"
        f"hier ist Ihr Kostenvoranschlag für {kennzeichen} über {euro(brutto_cent)} (inkl. MwSt.).\n"
        f"Bitte schauen Sie ihn sich an und geben Sie ihn mit einem Klick frei:\n"
        f"{link}\n\n"
        f"Viele Grüße\n{werkstatt_name}"
    )


def telefon_fuer_whatsapp(telefon) -> str:
    """Macht aus einer deutschen Telefonnummer das Format fuer wa.me.

    '0171 / 123 45 67' -> '491711234567'
    '+49 171 1234567'  -> '491711234567'
    '0049 171 1234567' -> '491711234567'
    Leer oder Unsinn  -> '' (dann waehlt der Meister den Kontakt in WhatsApp selbst)
    """
    if not telefon:
        return ""
    ziffern = re.sub(r"\D", "", telefon)  # alles ausser Ziffern weg
    if telefon.strip().startswith("+"):
        return ziffern
    if ziffern.startswith("00"):
        return ziffern[2:]
    if ziffern.startswith("0"):
        return "49" + ziffern[1:]
    return ziffern


def whatsapp_link(telefon, text: str) -> str:
    """Link, der WhatsApp mit fertigem Text oeffnet (Meisters eigenes WhatsApp, kostenlos)."""
    nummer = telefon_fuer_whatsapp(telefon)
    return f"https://wa.me/{nummer}?text={quote(text)}"


def ortszeit(zeitpunkt) -> str:
    """Zeitpunkt (gespeichert in UTC) als deutsche Uhrzeit: '15.12.2026, 14:05 Uhr'."""
    if zeitpunkt is None:
        return ""
    if zeitpunkt.tzinfo is None:  # SQLite vergisst die Zeitzone, es ist aber UTC
        zeitpunkt = zeitpunkt.replace(tzinfo=timezone.utc)
    berlin = zeitpunkt.astimezone(ZoneInfo("Europe/Berlin"))
    return berlin.strftime("%d.%m.%Y, %H:%M Uhr")


def jetzt() -> datetime:
    return datetime.now(timezone.utc)
