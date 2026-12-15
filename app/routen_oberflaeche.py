"""
Die Meister-Oberflaeche: echte Webseiten statt JSON.

Bild dazu: routen_kva.py sind die Schalter im Hinterzimmer (nur Daten).
Diese Datei ist der Verkaufsraum vorne: Sie holt die Daten und steckt sie in
eine "Schablone" (Template, Ordner app/templates), heraus kommt eine fertige
HTML-Seite fuer den Browser. Die Schablonen-Sprache heisst Jinja2.

Seiten:
    /meister                       Auftragsliste
    /meister/auftraege/{id}        ein Auftrag: Befund eingeben, "KVA erstellen"
    /meister/kva/{id}              KVA-Tabelle zum Bearbeiten und Freigeben

Noch ohne Login (kommt in Baustein 6). Bis dahin sieht man alle Werkstaetten.
"""

from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlmodel import Session, select

from app.datenbank import hole_session
from app.ki import hole_ki
from app.kva import positionen_holen, summen_berechnen, zeilensumme_cent
from app.modelle import (Auftrag, Fahrzeug, Kostenvoranschlag, KVAStatus, Kunde,
                         Werkstatt)
from app.routen_kva import (BefundEingabe, hole_kva_oder_404, kva_aus_befund_erzeugen,
                            kva_freigeben)

router = APIRouter(prefix="/meister", include_in_schema=False)

# Ordner mit den Schablonen (app/templates)
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")


def euro_ohne_zeichen(cent: int) -> str:
    """5550 -> '55,50'  (deutsche Schreibweise mit Komma, fuer Eingabefelder)"""
    return f"{cent / 100:.2f}".replace(".", ",")


def euro(cent: int) -> str:
    """5550 -> '55,50 €'"""
    return euro_ohne_zeichen(cent) + " €"


# Filter kann man in der Schablone so benutzen:  {{ betrag | euro }}
templates.env.filters["euro"] = euro
templates.env.filters["euro_ohne_zeichen"] = euro_ohne_zeichen
# Funktion, die man in der Schablone aufrufen kann:  {{ zeilensumme(p) }}
templates.env.globals["zeilensumme"] = zeilensumme_cent

# Status auf Deutsch fuer die Anzeige
STATUS_TEXT = {
    "offen": "Offen",
    "kva_erstellt": "KVA erstellt",
    "freigegeben": "Freigegeben",
    "erledigt": "Erledigt",
    "abgerechnet": "Abgerechnet",
}


def hole_auftrag_oder_404(session: Session, auftrag_id: int) -> Auftrag:
    auftrag = session.get(Auftrag, auftrag_id)
    if auftrag is None:
        raise HTTPException(404, "Auftrag nicht gefunden")
    return auftrag


# --- Seite 1: Auftragsliste -------------------------------------------------

@router.get("")
def auftragsliste(request: Request, session: Session = Depends(hole_session)):
    auftraege = session.exec(select(Auftrag).order_by(Auftrag.id.desc())).all()

    zeilen = []
    for auftrag in auftraege:
        fahrzeug = session.get(Fahrzeug, auftrag.fahrzeug_id)
        kunde = session.get(Kunde, fahrzeug.kunde_id)
        zeilen.append({
            "auftrag": auftrag,
            "fahrzeug": fahrzeug,
            "kunde": kunde,
            "status_text": STATUS_TEXT.get(auftrag.status.value, auftrag.status.value),
        })

    return templates.TemplateResponse(request, "auftragsliste.html", {"zeilen": zeilen})


# --- Seite 2: Ein Auftrag ---------------------------------------------------

@router.get("/auftraege/{auftrag_id}")
def auftrag_seite(auftrag_id: int, request: Request,
                  session: Session = Depends(hole_session)):
    auftrag = hole_auftrag_oder_404(session, auftrag_id)
    fahrzeug = session.get(Fahrzeug, auftrag.fahrzeug_id)
    kunde = session.get(Kunde, fahrzeug.kunde_id)
    # Alle KVAs zu diesem Auftrag, neuester zuerst
    kvas = session.exec(
        select(Kostenvoranschlag)
        .where(Kostenvoranschlag.auftrag_id == auftrag.id)
        .order_by(Kostenvoranschlag.id.desc())
    ).all()
    return templates.TemplateResponse(request, "auftrag.html", {
        "auftrag": auftrag, "fahrzeug": fahrzeug, "kunde": kunde, "kvas": kvas,
        "status_text": STATUS_TEXT.get(auftrag.status.value, auftrag.status.value),
    })


@router.post("/auftraege/{auftrag_id}/kva")
def kva_erstellen_formular(auftrag_id: int, befund: str = Form(...),
                           session: Session = Depends(hole_session),
                           ki=Depends(hole_ki)):
    """Das Formular 'KVA erstellen' landet hier.

    Wir benutzen einfach den Schalter aus Baustein 2 und leiten danach
    zur KVA-Seite weiter (303 = "geh jetzt bitte zu dieser Seite").
    """
    hole_auftrag_oder_404(session, auftrag_id)
    kva = kva_aus_befund_erzeugen(auftrag_id, BefundEingabe(befund=befund), session, ki)
    return RedirectResponse(f"/meister/kva/{kva['id']}", status_code=303)


# --- Seite 3: KVA bearbeiten ------------------------------------------------

@router.get("/kva/{kva_id}")
def kva_seite(kva_id: int, request: Request, session: Session = Depends(hole_session)):
    kva = hole_kva_oder_404(session, kva_id)
    auftrag = session.get(Auftrag, kva.auftrag_id)
    fahrzeug = session.get(Fahrzeug, auftrag.fahrzeug_id)
    werkstatt = session.get(Werkstatt, kva.werkstatt_id)
    positionen = positionen_holen(session, kva.id)
    return templates.TemplateResponse(request, "kva.html", {
        "kva": kva, "auftrag": auftrag, "fahrzeug": fahrzeug, "werkstatt": werkstatt,
        "positionen": positionen,
        "summen": summen_berechnen(positionen, kva.mwst_prozent),
        "gesperrt": kva.status != KVAStatus.ENTWURF,
    })


@router.post("/kva/{kva_id}/freigeben")
def kva_freigeben_formular(kva_id: int, session: Session = Depends(hole_session)):
    kva_freigeben(kva_id, session)  # Schalter aus Baustein 2
    return RedirectResponse(f"/meister/kva/{kva_id}", status_code=303)
