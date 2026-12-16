"""
Rechnungs-Seiten (Baustein 5):

    POST /meister/kva/{id}/rechnung      Rechnung aus angenommenem KVA erstellen
    GET  /meister/rechnungen             Liste aller Rechnungen
    GET  /meister/rechnungen?suche=...   Suche nach Nummer, Kunde, Kennzeichen, Zeitraum
    GET  /meister/rechnungen/{id}        Rechnung ansehen (mit Herunterladen/Drucken)
    GET  /meister/rechnungen/{id}.pdf    PDF (im Browser; ?herunterladen=1 speichert es)
"""

from datetime import date
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlmodel import Session, select

from app.anmeldung import aktuelle_werkstatt, aktueller_nutzer, darf_rechnungen
from app.datenbank import hole_session
from app.kva import positionen_holen
from app.modelle import Auftrag, Fahrzeug, Kostenvoranschlag, Nutzer, Rechnung, Werkstatt
from app.rechnung import RechnungFehler, rechnung_erstellen
from app.vorlagen import templates

router = APIRouter(prefix="/meister", include_in_schema=False,
                   dependencies=[Depends(aktueller_nutzer)])


@router.post("/kva/{kva_id}/rechnung")
def rechnung_erstellen_formular(kva_id: int, leistungsdatum: date = Form(...),
                                session: Session = Depends(hole_session),
                                werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                                nutzer: Nutzer = Depends(aktueller_nutzer)):
    if not darf_rechnungen(nutzer):
        raise HTTPException(403, "Rechnungen erstellt bei euch der Chef (oder wer dafür freigeschaltet ist).")
    kva = session.get(Kostenvoranschlag, kva_id)
    if kva is None or kva.werkstatt_id != werkstatt.id:
        raise HTTPException(404, "KVA nicht gefunden")
    try:
        rechnung_erstellen(session, kva, leistungsdatum)
    except RechnungFehler as fehler:
        session.rollback()
        return RedirectResponse(f"/meister/kva/{kva_id}?fehler={quote(str(fehler))}",
                                status_code=303)
    return RedirectResponse(f"/meister/kva/{kva_id}", status_code=303)


def rechnung_oder_404(session: Session, rechnung_id: int, werkstatt: Werkstatt) -> Rechnung:
    rechnung = session.get(Rechnung, rechnung_id)
    if rechnung is None or rechnung.werkstatt_id != werkstatt.id:
        raise HTTPException(404, "Rechnung nicht gefunden")
    return rechnung


def kennzeichen_zur_rechnung(session: Session, rechnung: Rechnung) -> str:
    auftrag = session.get(Auftrag, rechnung.auftrag_id)
    return session.get(Fahrzeug, auftrag.fahrzeug_id).kennzeichen


@router.get("/rechnungen")
def rechnungsliste(request: Request, suche: str = "", von: Optional[date] = None,
                   bis: Optional[date] = None, session: Session = Depends(hole_session),
                   werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
    """Liste aller Rechnungen. Suche nach Nummer, Kunde oder Kennzeichen, dazu Zeitraum."""
    abfrage = select(Rechnung).where(Rechnung.werkstatt_id == werkstatt.id)
    if von:
        abfrage = abfrage.where(Rechnung.rechnungsdatum >= von)
    if bis:
        abfrage = abfrage.where(Rechnung.rechnungsdatum <= bis)

    suchwort = suche.strip().lower()
    zeilen = []
    for r in session.exec(abfrage.order_by(Rechnung.nummer.desc())).all():
        kennzeichen = kennzeichen_zur_rechnung(session, r)
        # Kennzeichen ohne Leer-/Bindestrich vergleichen: "olab" findet "OL-AB 123"
        text = f"{r.rechnungsnummer} {r.kunde_name} {kennzeichen}".lower()
        text += " " + text.replace(" ", "").replace("-", "")
        if suchwort and suchwort.replace(" ", "").replace("-", "") not in text and suchwort not in text:
            continue
        zeilen.append({"rechnung": r, "kennzeichen": kennzeichen})

    summe = sum(z["rechnung"].brutto_cent for z in zeilen)
    return templates.TemplateResponse(request, "rechnungen.html", {
        "zeilen": zeilen, "summe": summe, "suche": suche,
        "von": von.isoformat() if von else "", "bis": bis.isoformat() if bis else "",
    })


@router.get("/rechnungen/{rechnung_id:int}")
def rechnung_ansehen(rechnung_id: int, request: Request, session: Session = Depends(hole_session),
                     werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
    """Rechnung im Browser ansehen. Herunterladen und Drucken sind eigene Knoepfe."""
    rechnung = rechnung_oder_404(session, rechnung_id, werkstatt)
    # Die Positionen stehen im KVA. Der ist nach der Zustimmung gesperrt, also dieselben wie im PDF.
    positionen = positionen_holen(session, rechnung.kva_id)
    return templates.TemplateResponse(request, "rechnung.html", {
        "rechnung": rechnung, "positionen": positionen,
        "kennzeichen": kennzeichen_zur_rechnung(session, rechnung),
    })


@router.get("/rechnungen/{rechnung_id}.pdf")
def rechnung_pdf(rechnung_id: int, herunterladen: bool = False,
                 session: Session = Depends(hole_session),
                 werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
    """Das PDF. Normal wird es im Browser angezeigt (zum Ansehen/Drucken),
    mit ?herunterladen=1 als Datei gespeichert."""
    rechnung = rechnung_oder_404(session, rechnung_id, werkstatt)
    dateiname = f"Rechnung_{rechnung.rechnungsnummer}.pdf"
    art = "attachment" if herunterladen else "inline"
    return Response(rechnung.pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'{art}; filename="{dateiname}"'})
