"""
Seiten nur fuer den Betreiber der App (dich), nicht fuer die Werkstaetten:

    /betreiber/fehler     die letzten technischen Fehler (KI, E-Mail, Programmfehler)

Betreiber wird man im Terminal:  python -m app.verwaltung betreiber
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session, delete, select

from app.anmeldung import aktuelle_werkstatt, nur_betreiber
from app.datenbank import hole_session
from app.modelle import Fehlerbericht, Nutzer, Werkstatt
from app.vorlagen import templates

router = APIRouter(prefix="/betreiber", include_in_schema=False,
                   dependencies=[Depends(nur_betreiber), Depends(aktuelle_werkstatt)])


@router.get("/fehler")
def fehlerliste(request: Request, session: Session = Depends(hole_session)):
    berichte = session.exec(select(Fehlerbericht).order_by(Fehlerbericht.id.desc()).limit(200)).all()
    werkstaetten = {w.id: w.name for w in session.exec(select(Werkstatt)).all()}
    nutzer = {n.id: (n.name or n.email) for n in session.exec(select(Nutzer)).all()}
    return templates.TemplateResponse(request, "betreiber_fehler.html", {
        "berichte": berichte, "werkstaetten": werkstaetten, "nutzer": nutzer})


@router.post("/fehler/leeren")
def fehlerliste_leeren(session: Session = Depends(hole_session)):
    session.exec(delete(Fehlerbericht))
    session.commit()
    return RedirectResponse("/betreiber/fehler", status_code=303)
