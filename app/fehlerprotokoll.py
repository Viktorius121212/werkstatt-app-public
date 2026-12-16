"""
Fehlerprotokoll: Technische Fehler aufschreiben, statt sie Werkstatt oder Kunden zu zeigen.

Bild dazu: Das Fahrtenbuch im Handschuhfach. Die Werkstatt sieht nur "Vorschlag ohne
KI-Unterstuetzung erstellt, bitte pruefen". Was genau los war (KI aus, Zeitueberschreitung,
Programmfehler ...), steht hier drin. Der Betreiber (du) liest es unter /betreiber/fehler.

Ist E-Mail eingerichtet (SMTP_HOST) und BETREIBER_EMAIL gesetzt, bekommt der Betreiber
zusaetzlich eine kurze E-Mail.

Zwei Wege:
    melden(session, ...)  sofort speichern (wenn man eine Datenbank-Session hat)
    merken(...)           erst mal nur merken (z. B. in ki.py, da gibt es keine Session),
                          speichern(session, ...) schreibt die gemerkten Fehler spaeter weg
"""

import os
from contextvars import ContextVar
from typing import Optional

from sqlmodel import Session

from app.email_versand import email_aktiv, email_senden
from app.modelle import Fehlerbericht

# Gemerkte Fehler der aktuellen Anfrage (jede Anfrage hat ihre eigene Liste)
_gemerkt: ContextVar[Optional[list]] = ContextVar("gemerkte_fehler", default=None)


def merken(ort: str, meldung: str, details: str = "") -> None:
    liste = _gemerkt.get()
    if liste is None:
        liste = []
        _gemerkt.set(liste)
    liste.append((ort, meldung, details))
    print(f"[Fehler] {ort}: {meldung}", flush=True)  # auch im Terminal sichtbar


def melden(session: Session, ort: str, meldung: str, details: str = "",
           werkstatt_id: Optional[int] = None, nutzer_id: Optional[int] = None) -> None:
    """Einen Fehler sofort ins Protokoll schreiben. Darf selbst nie abstuerzen."""
    try:
        session.add(Fehlerbericht(ort=ort[:200], meldung=meldung[:500], details=details[:20000],
                                  werkstatt_id=werkstatt_id, nutzer_id=nutzer_id))
        session.commit()
    except Exception as fehler:  # z. B. Datenbank kaputt: dann wenigstens ins Terminal
        session.rollback()
        print(f"[Fehler] Konnte Fehler nicht speichern: {fehler}", flush=True)
    print(f"[Fehler] {ort}: {meldung}", flush=True)
    betreiber_benachrichtigen(ort, meldung, details)


def speichern(session: Session, werkstatt_id: Optional[int] = None,
              nutzer_id: Optional[int] = None) -> None:
    """Alle mit merken() gemerkten Fehler ins Protokoll schreiben."""
    liste = _gemerkt.get() or []
    _gemerkt.set([])
    for ort, meldung, details in liste:
        melden(session, ort, meldung, details, werkstatt_id, nutzer_id)


def betreiber_benachrichtigen(ort: str, meldung: str, details: str) -> None:
    an = os.getenv("BETREIBER_EMAIL")
    if not an or not email_aktiv():
        return
    try:
        email_senden(an, f"Werkstatt-App: Fehler bei {ort}", f"{meldung}\n\n{details}",
                     "Werkstatt-App", an)
    except Exception as fehler:
        print(f"[Fehler] E-Mail an Betreiber ging nicht: {fehler}", flush=True)
