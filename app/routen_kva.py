"""
Die "Schalter" (API-Endpunkte) fuer den Kostenvoranschlag.

Bild dazu: Jeder Endpunkt ist ein Schalter am Tresen. Die Meister-Oberflaeche
(Baustein 3) geht spaeter genau an diese Schalter. Jetzt kannst du sie schon
unter http://127.0.0.1:8000/docs ausprobieren.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, SQLModel, select

from app.anmeldung import aktuelle_werkstatt, aktueller_nutzer
from app.datenbank import hole_session
from app.ki import hole_ki
from app.kundenlink import token_erzeugen
from app.kva import (entwurf_aus_vorschlag, kva_ueberarbeiten, positionen_holen,
                     summen_berechnen)
from app.modelle import (Auftrag, Auftragsstatus, Kostenvoranschlag, KVAPosition,
                         KundenEntscheidung, KVAStatus, Positionsart, Preisposition,
                         Werkstatt)

# Alle Schalter hier brauchen einen Login (Baustein 6)
router = APIRouter(tags=["Kostenvoranschlag"], dependencies=[Depends(aktueller_nutzer)])


# --- Was man an die Schalter schicken darf (Formulare) ---------------------

class BefundEingabe(SQLModel):
    befund: Optional[str] = None  # leer = Befund aus dem Auftrag nehmen


class PositionNeu(SQLModel):
    art: Positionsart = Positionsart.TEIL
    bezeichnung: str
    menge: float = 1
    einheit: str = "Stück"
    einzelpreis_cent: int


class PositionAenderung(SQLModel):
    """Alles optional: Nur was mitgeschickt wird, wird geaendert."""
    bezeichnung: Optional[str] = None
    menge: Optional[float] = None
    einheit: Optional[str] = None
    einzelpreis_cent: Optional[int] = None


# --- Hilfsfunktionen --------------------------------------------------------

def kva_anzeigen(session: Session, kva: Kostenvoranschlag) -> dict:
    """KVA + Positionen + Summen in einem Paket."""
    positionen = positionen_holen(session, kva.id)
    return {**kva.model_dump(), "positionen": positionen,
            **summen_berechnen(positionen, kva.mwst_prozent)}


def hole_kva_oder_404(session: Session, kva_id: int, werkstatt: Werkstatt) -> Kostenvoranschlag:
    """KVA holen, aber NUR wenn er zur eigenen Werkstatt gehoert (sonst 404)."""
    kva = session.get(Kostenvoranschlag, kva_id)
    if kva is None or kva.werkstatt_id != werkstatt.id:
        raise HTTPException(404, "KVA nicht gefunden")
    return kva


def nur_im_entwurf(kva: Kostenvoranschlag) -> None:
    if kva.status != KVAStatus.ENTWURF:
        raise HTTPException(409, "KVA ist schon freigegeben und kann nicht mehr geaendert werden")


# --- Die Schalter -----------------------------------------------------------

@router.post("/auftraege/{auftrag_id}/kva")
def kva_aus_befund_erzeugen(auftrag_id: int, eingabe: BefundEingabe,
                            session: Session = Depends(hole_session),
                            ki=Depends(hole_ki),
                            werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
    """Befund -> KI-Vorschlag -> KVA-Entwurf mit Preisen aus der Preisliste."""
    auftrag = session.get(Auftrag, auftrag_id)
    if auftrag is None or auftrag.werkstatt_id != werkstatt.id:
        raise HTTPException(404, "Auftrag nicht gefunden")
    if eingabe.befund:
        auftrag.befund = eingabe.befund
    if not auftrag.befund.strip():
        raise HTTPException(400, "Befund ist leer")

    preisliste = session.exec(
        select(Preisposition).where(Preisposition.werkstatt_id == auftrag.werkstatt_id,
                                    Preisposition.aktiv == True)  # noqa: E712 (nur aktive Preise)
    ).all()
    vorschlag, quelle = ki(auftrag.befund, preisliste)

    kva = entwurf_aus_vorschlag(session, auftrag, vorschlag, quelle)
    auftrag.status = Auftragsstatus.KVA_ERSTELLT
    session.add(auftrag)
    session.commit()
    session.refresh(kva)
    return kva_anzeigen(session, kva)


@router.get("/kva/{kva_id}")
def kva_holen(kva_id: int, session: Session = Depends(hole_session),
              werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
    return kva_anzeigen(session, hole_kva_oder_404(session, kva_id, werkstatt))


@router.post("/kva/{kva_id}/positionen")
def position_hinzufuegen(kva_id: int, neu: PositionNeu,
                         session: Session = Depends(hole_session),
                         werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
    kva = hole_kva_oder_404(session, kva_id, werkstatt)
    nur_im_entwurf(kva)
    session.add(KVAPosition(werkstatt_id=kva.werkstatt_id, kva_id=kva.id, **neu.model_dump()))
    session.commit()
    return kva_anzeigen(session, kva)


@router.patch("/kva/{kva_id}/positionen/{position_id}")
def position_aendern(kva_id: int, position_id: int, aenderung: PositionAenderung,
                     session: Session = Depends(hole_session),
                     werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
    kva = hole_kva_oder_404(session, kva_id, werkstatt)
    nur_im_entwurf(kva)
    position = session.get(KVAPosition, position_id)
    if position is None or position.kva_id != kva.id:
        raise HTTPException(404, "Position nicht gefunden")
    # exclude_unset: nur die Felder, die wirklich mitgeschickt wurden
    for feld, wert in aenderung.model_dump(exclude_unset=True).items():
        setattr(position, feld, wert)
    session.add(position)
    session.commit()
    return kva_anzeigen(session, kva)


@router.delete("/kva/{kva_id}/positionen/{position_id}")
def position_loeschen(kva_id: int, position_id: int,
                      session: Session = Depends(hole_session),
                      werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
    kva = hole_kva_oder_404(session, kva_id, werkstatt)
    nur_im_entwurf(kva)
    position = session.get(KVAPosition, position_id)
    if position is None or position.kva_id != kva.id:
        raise HTTPException(404, "Position nicht gefunden")
    session.delete(position)
    session.commit()
    return kva_anzeigen(session, kva)


@router.post("/kva/{kva_id}/freigeben")
def kva_freigeben(kva_id: int, session: Session = Depends(hole_session),
                  werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
    """Meister ist fertig: Entwurf -> freigegeben. Danach keine Aenderungen mehr.

    Gleichzeitig bekommt der KVA seinen geheimen Kundenlink (Baustein 4).
    """
    kva = hole_kva_oder_404(session, kva_id, werkstatt)
    nur_im_entwurf(kva)
    kva.status = KVAStatus.FREIGEGEBEN
    kva.kunden_token = token_erzeugen()
    auftrag = session.get(Auftrag, kva.auftrag_id)
    auftrag.status = Auftragsstatus.GESENDET
    session.add(auftrag)
    session.add(kva)
    session.commit()
    session.refresh(kva)
    return kva_anzeigen(session, kva)


@router.post("/kva/{kva_id}/ueberarbeiten")
def kva_ueberarbeiten_schalter(kva_id: int, session: Session = Depends(hole_session),
                               werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
    """Freigegebenen KVA noch mal aendern: legt Version 2 (3, ...) als Entwurf an.

    Geht nur, wenn der Kunde ABGELEHNT hat. Solange er noch nicht geantwortet hat,
    bleibt der KVA gesperrt (er hat ja den Link und soll nicht "unter der Hand" was anderes sehen).
    """
    alt = hole_kva_oder_404(session, kva_id, werkstatt)
    if alt.status != KVAStatus.FREIGEGEBEN:
        raise HTTPException(409, "Ein Entwurf kann direkt bearbeitet werden")
    if alt.ersetzt_durch_id is not None:
        raise HTTPException(409, "Es gibt schon eine neuere Version")
    if alt.kunde_entscheidung != KundenEntscheidung.ABGELEHNT:
        raise HTTPException(409, "Überarbeiten geht nur, wenn der Kunde abgelehnt hat")
    neu = kva_ueberarbeiten(session, alt)
    return kva_anzeigen(session, neu)
