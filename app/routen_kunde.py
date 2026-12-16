"""
Die Kundenseite (Baustein 4): /k/<token>

Oeffentlich, ohne Login. Der lange, zufaellige Token im Link ist der Schluessel.
Der Kunde sieht seinen KVA und klickt "Freigeben" oder "Ablehnen".
"""

import re
from typing import Optional

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session, select

from app import fehlerprotokoll
from app.datenbank import hole_session
from app.email_versand import email_aktiv, email_senden
from app.kundenlink import basis_url, jetzt
from app.kva import positionen_holen, summen_berechnen
from app.modelle import (Auftrag, Auftragsstatus, Fahrzeug, Kostenvoranschlag,
                         KundenEntscheidung, KVAStatus, Werkstatt)
from app.vorlagen import templates

router = APIRouter(prefix="/k", include_in_schema=False)


MIN_TEIL_LAENGE = 24  # so viele Zeichen muessen mindestens stimmen (praktisch nicht zu erraten)


def hole_kva_per_token(session: Session, token: str) -> Kostenvoranschlag:
    """Sucht den KVA zum Token. Falscher Token -> 404 (wir verraten nichts).

    Hat ein Messenger den Link am Ende abgeschnitten (z. B. ein "_" oder "-" am Schluss
    weggelassen), finden wir den KVA trotzdem, wenn genau EINER mit diesem Anfang passt.
    """
    # Leerzeichen, Zeilenumbrueche, Punkte usw. weg, die beim Kopieren/Weiterleiten
    # mit in den Link rutschen (z. B. "/k/ R3KIC..." oder "/k/R3KIC...).").
    token = re.sub(r"[^A-Za-z0-9_-]", "", token)
    kva = session.exec(
        select(Kostenvoranschlag).where(Kostenvoranschlag.kunden_token == token)
    ).first()
    if kva is None and len(token) >= MIN_TEIL_LAENGE:
        passend = session.exec(select(Kostenvoranschlag).where(
            Kostenvoranschlag.kunden_token.startswith(token, autoescape=True))).all()
        if len(passend) == 1:
            kva = passend[0]
    if kva is None or kva.status != KVAStatus.FREIGEGEBEN:
        # Fuer die Fehlersuche (Betreiber-Seite "Fehlerprotokoll"): warum nicht gefunden?
        grund = ("KVA ist noch Entwurf" if kva is not None else
                 f"kein KVA mit diesem Link (Link-Teil {len(token)} Zeichen lang, erwartet 32; "
                 f"KVAs mit Link in dieser Datenbank: "
                 f"{len(session.exec(select(Kostenvoranschlag.id).where(Kostenvoranschlag.kunden_token != None)).all())})")  # noqa: E711
        fehlerprotokoll.melden(session, "Kundenlink geöffnet", f"Nicht gefunden: {grund}",
                               f"Anfang des Links: /k/{token[:6]}…")
        raise HTTPException(404, "Diesen Kostenvoranschlag gibt es nicht (mehr).")
    return kva


def entscheidung_speichern(session: Session, kva: Kostenvoranschlag,
                           entscheidung: KundenEntscheidung,
                           nachricht: Optional[str] = None,
                           telefonisch: bool = False) -> None:
    """Speichert Ja/Nein des Kunden mit Zeitstempel und setzt den Auftragsstatus.

    Wird auch vom Meister benutzt, wenn der Kunde am Telefon zusagt.
    Eine Entscheidung kann nicht nachtraeglich geaendert werden.
    """
    if kva.ersetzt_durch_id is not None:
        raise HTTPException(409, "Dieser Kostenvoranschlag wurde durch eine neue Version ersetzt.")
    if kva.kunde_entscheidung is not None:
        raise HTTPException(409, "Der Kunde hat schon entschieden.")
    auftrag = session.get(Auftrag, kva.auftrag_id)
    if auftrag.status == Auftragsstatus.STORNIERT:
        raise HTTPException(409, "Dieser Auftrag wurde storniert.")
    kva.kunde_entscheidung = entscheidung
    kva.kunde_entschieden_am = jetzt()
    kva.kunde_nachricht = (nachricht or "").strip() or None
    kva.telefonisch = telefonisch
    # Meister soll die Antwort bemerken (Zaehler oben im Menue). Telefonisch weiss er es ja schon.
    kva.antwort_ungelesen = not telefonisch

    if entscheidung == KundenEntscheidung.ANGENOMMEN:
        auftrag.status = Auftragsstatus.FREIGEGEBEN
    else:
        auftrag.status = Auftragsstatus.ABGELEHNT
    session.add(kva)
    session.add(auftrag)
    session.commit()


def werkstatt_benachrichtigen(request: Request, session: Session,
                              kva: Kostenvoranschlag) -> None:
    """Schickt der Werkstatt eine kurze E-Mail, dass der Kunde geantwortet hat.

    Nur wenn E-Mail eingerichtet ist. Klappt es nicht, ist das nicht schlimm:
    der Hinweis in der App kommt trotzdem.
    """
    if not email_aktiv():
        return
    werkstatt = session.get(Werkstatt, kva.werkstatt_id)
    auftrag = session.get(Auftrag, kva.auftrag_id)
    fahrzeug = session.get(Fahrzeug, auftrag.fahrzeug_id)
    angenommen = kva.kunde_entscheidung == KundenEntscheidung.ANGENOMMEN
    wort = "FREIGEGEBEN" if angenommen else "ABGELEHNT"
    text = f"Der Kunde hat den Kostenvoranschlag für {fahrzeug.kennzeichen} {wort}.\n"
    if kva.kunde_nachricht:
        text += f"\nNachricht vom Kunden:\n{kva.kunde_nachricht}\n"
    text += f"\nZum KVA: {basis_url(request)}/meister/kva/{kva.id}\n"
    try:
        email_senden(werkstatt.email, f"KVA {fahrzeug.kennzeichen}: {wort.lower()}", text,
                     "Werkstatt-App", werkstatt.email)
    except Exception as fehler:
        fehlerprotokoll.melden(session, "E-Mail an Werkstatt", repr(fehler),
                               werkstatt_id=kva.werkstatt_id)


@router.get("/{token}")
def kundenseite(token: str, request: Request, session: Session = Depends(hole_session)):
    kva = hole_kva_per_token(session, token)
    auftrag = session.get(Auftrag, kva.auftrag_id)
    positionen = positionen_holen(session, kva.id)
    antwort = templates.TemplateResponse(request, "kunde.html", {
        "kva": kva,
        "fahrzeug": session.get(Fahrzeug, auftrag.fahrzeug_id),
        "werkstatt": session.get(Werkstatt, kva.werkstatt_id),
        "positionen": positionen,
        "summen": summen_berechnen(positionen, kva.mwst_prozent),
        "token": kva.kunden_token,
        "ersetzt": kva.ersetzt_durch_id is not None,
        "storniert": auftrag.status == Auftragsstatus.STORNIERT,
    })
    # Der Link soll nicht ueber "Referer" an andere Seiten weitergegeben werden
    antwort.headers["Referrer-Policy"] = "no-referrer"
    return antwort


@router.post("/{token}/annehmen")
def kunde_nimmt_an(token: str, request: Request, session: Session = Depends(hole_session)):
    kva = hole_kva_per_token(session, token)
    entscheidung_speichern(session, kva, KundenEntscheidung.ANGENOMMEN)
    werkstatt_benachrichtigen(request, session, kva)
    return RedirectResponse(f"/k/{kva.kunden_token}", status_code=303)


@router.post("/{token}/ablehnen")
def kunde_lehnt_ab(token: str, request: Request, nachricht: str = Form(""),
                   session: Session = Depends(hole_session)):
    kva = hole_kva_per_token(session, token)
    entscheidung_speichern(session, kva, KundenEntscheidung.ABGELEHNT, nachricht)
    werkstatt_benachrichtigen(request, session, kva)
    return RedirectResponse(f"/k/{kva.kunden_token}", status_code=303)


@router.get("/{token}/kostenvoranschlag.pdf")
def kunde_pdf(token: str, session: Session = Depends(hole_session)):
    """Der Kunde kann seinen KVA als PDF speichern oder ausdrucken."""
    from app.routen_oberflaeche import kva_pdf_antwort  # hier, damit es keinen Import-Kreis gibt
    return kva_pdf_antwort(session, hole_kva_per_token(session, token), herunterladen=False)
