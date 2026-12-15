"""
Rechnungs-Seiten (Baustein 5):

    POST /meister/kva/{id}/rechnung      Rechnung aus angenommenem KVA erstellen
    GET  /meister/rechnungen             Liste aller Rechnungen
    GET  /meister/rechnungen/{id}.pdf    PDF herunterladen
"""

from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlmodel import Session, select

from app.anmeldung import aktuelle_werkstatt, aktueller_nutzer
from app.datenbank import hole_session
from app.modelle import Kostenvoranschlag, Rechnung, Werkstatt
from app.rechnung import RechnungFehler, rechnung_erstellen
from app.vorlagen import templates

router = APIRouter(prefix="/meister", include_in_schema=False,
                   dependencies=[Depends(aktueller_nutzer)])


@router.post("/kva/{kva_id}/rechnung")
def rechnung_erstellen_formular(kva_id: int, leistungsdatum: date = Form(...),
                                session: Session = Depends(hole_session),
                                werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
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


@router.get("/rechnungen")
def rechnungsliste(request: Request, session: Session = Depends(hole_session),
                   werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
    rechnungen = session.exec(
        select(Rechnung).where(Rechnung.werkstatt_id == werkstatt.id)
        .order_by(Rechnung.nummer.desc())
    ).all()
    return templates.TemplateResponse(request, "rechnungen.html", {"rechnungen": rechnungen})


@router.get("/rechnungen/{rechnung_id}.pdf")
def rechnung_pdf(rechnung_id: int, session: Session = Depends(hole_session),
                 werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
    rechnung = session.get(Rechnung, rechnung_id)
    if rechnung is None or rechnung.werkstatt_id != werkstatt.id:
        raise HTTPException(404, "Rechnung nicht gefunden")
    dateiname = f"Rechnung_{rechnung.rechnungsnummer}.pdf"
    return Response(rechnung.pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{dateiname}"'})
