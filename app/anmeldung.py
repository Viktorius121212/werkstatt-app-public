"""
Login (Baustein 6): Wer ist gerade angemeldet und zu welcher Werkstatt gehoert er?

Bild dazu: Beim Anmelden bekommt der Browser einen Besucherausweis (Cookie).
Bei jeder Seite zeigt der Browser den Ausweis vor. Wir schauen nach, ob der
Ausweis gueltig ist und fuer welche Werkstatt er gilt. Ohne Ausweis geht es
zurueck zur Anmeldeseite.

Jede geschuetzte Seite holt sich die Werkstatt mit
    werkstatt: Werkstatt = Depends(aktuelle_werkstatt)
und zeigt NUR Daten mit dieser werkstatt_id.

Einstellungen:
    COOKIE_SICHER  "1" = Cookie nur ueber HTTPS senden (auf dem Server einschalten!)
"""

import os
import time
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session, select

from app.datenbank import hole_session
from app.modelle import Nutzer, Sitzung, Werkstatt
from app.sicherheit import neues_token, passwort_pruefen, token_hash
from app.vorlagen import templates

COOKIE_NAME = "sitzung"
SITZUNG_TAGE = 30  # so lange bleibt man angemeldet

router = APIRouter(include_in_schema=False)


class NichtAngemeldet(Exception):
    """Wird geworfen, wenn kein gueltiger Ausweis da ist. main.py macht daraus
    eine Weiterleitung zur Anmeldung (Webseiten) oder Fehler 401 (API)."""


def utc_jetzt() -> datetime:
    return datetime.now(timezone.utc)


def als_utc(zeit: datetime) -> datetime:
    """SQLite vergisst die Zeitzone. Wir speichern immer UTC, also wieder dranhaengen."""
    return zeit if zeit.tzinfo else zeit.replace(tzinfo=timezone.utc)


def aktueller_nutzer(request: Request, session: Session = Depends(hole_session)) -> Nutzer:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise NichtAngemeldet()
    sitzung = session.exec(select(Sitzung).where(Sitzung.token_hash == token_hash(token))).first()
    if sitzung is None or als_utc(sitzung.gueltig_bis) < utc_jetzt():
        raise NichtAngemeldet()
    nutzer = session.get(Nutzer, sitzung.nutzer_id)
    if nutzer is None or not nutzer.aktiv:
        raise NichtAngemeldet()
    return nutzer


def aktuelle_werkstatt(request: Request, nutzer: Nutzer = Depends(aktueller_nutzer),
                       session: Session = Depends(hole_session)) -> Werkstatt:
    # Fuer die Seiten merken (Zaehler "neue Kundenantworten" oben im Menue, siehe vorlagen.py)
    request.state.werkstatt_id = nutzer.werkstatt_id
    request.state.db = session
    request.state.angemeldet = anzeigename(nutzer)  # fuer "👤 Hans" oben im Menue
    request.state.nutzer = nutzer  # fuer Rolle (Chef?) und Aussehen in den Seiten
    return session.get(Werkstatt, nutzer.werkstatt_id)


def ist_chef(nutzer: Optional[Nutzer]) -> bool:
    return nutzer is not None and nutzer.rolle == "chef"


def darf_rechnungen(nutzer: Optional[Nutzer]) -> bool:
    """Rechnungen erstellen: der Chef immer, Mitarbeiter nur, wenn der Chef es eingeschaltet hat."""
    return nutzer is not None and (ist_chef(nutzer) or nutzer.darf_rechnungen)


def nur_chef(nutzer: Nutzer = Depends(aktueller_nutzer)) -> Nutzer:
    """Fuer Schalter, die nur der Chef benutzen darf (Preisliste, Einstellungen aendern)."""
    if not ist_chef(nutzer):
        raise HTTPException(403, "Das darf nur der Chef ändern.")
    return nutzer


def nur_betreiber(nutzer: Nutzer = Depends(aktueller_nutzer)) -> Nutzer:
    """Fuer Seiten, die nur der Betreiber der App (du) sehen darf, z. B. die Fehlerliste."""
    if not nutzer.betreiber:
        raise HTTPException(404, "Nicht gefunden")
    return nutzer


# --- Seiten: Anmelden und Abmelden ----------------------------------------------

def sicheres_ziel(weiter: Optional[str]) -> str:
    """Nach dem Login nur auf eigene Seiten weiterleiten (nicht auf fremde Webseiten)."""
    if weiter and weiter.startswith("/") and not weiter.startswith("//"):
        return weiter
    return "/meister"


@router.get("/login")
def login_seite(request: Request, weiter: str = "/meister", fehler: bool = False):
    return templates.TemplateResponse(request, "login.html",
                                      {"weiter": weiter, "fehler": fehler})


@router.post("/login")
def login(email: str = Form(...), passwort: str = Form(...), weiter: str = Form("/meister"),
          session: Session = Depends(hole_session)):
    nutzer = session.exec(select(Nutzer).where(Nutzer.email == email.strip().lower())).first()
    if nutzer is None or not nutzer.aktiv or not passwort_pruefen(passwort, nutzer.passwort_hash):
        time.sleep(1)  # bremst Leute, die Passwoerter durchprobieren
        return RedirectResponse(f"/login?fehler=true&weiter={quote(weiter)}", status_code=303)

    token = neues_token()
    session.add(Sitzung(token_hash=token_hash(token), nutzer_id=nutzer.id,
                        gueltig_bis=utc_jetzt() + timedelta(days=SITZUNG_TAGE)))
    session.commit()

    antwort = RedirectResponse(sicheres_ziel(weiter), status_code=303)
    antwort.set_cookie(
        COOKIE_NAME, token, max_age=SITZUNG_TAGE * 24 * 3600,
        httponly=True,       # JavaScript kommt nicht an das Cookie
        samesite="lax",      # fremde Webseiten koennen keine Formulare in deinem Namen abschicken
        secure=os.getenv("COOKIE_SICHER") == "1",  # nur ueber HTTPS (auf dem Server)
    )
    return antwort


@router.post("/abmelden")
def abmelden(request: Request, session: Session = Depends(hole_session)):
    token = request.cookies.get(COOKIE_NAME)
    if token:
        sitzung = session.exec(select(Sitzung).where(Sitzung.token_hash == token_hash(token))).first()
        if sitzung:
            session.delete(sitzung)
            session.commit()
    antwort = RedirectResponse("/login", status_code=303)
    antwort.delete_cookie(COOKIE_NAME)
    return antwort


def anzeigename(nutzer: Optional[Nutzer]) -> str:
    """Name fuer die Anzeige: 'Tom' oder, wenn kein Name eingetragen ist, die E-Mail."""
    if nutzer is None:
        return ""
    return nutzer.name or nutzer.email


def nutzer_der_werkstatt(session: Session, werkstatt_id: int) -> list[Nutzer]:
    return list(session.exec(
        select(Nutzer).where(Nutzer.werkstatt_id == werkstatt_id, Nutzer.aktiv == True,  # noqa: E712
                             Nutzer.betreiber == False)  # noqa: E712 (Betreiber arbeitet nicht mit)
        .order_by(Nutzer.name, Nutzer.email)
    ).all())
