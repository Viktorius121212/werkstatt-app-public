"""
Das Herzstueck: aus einem KI-Vorschlag wird ein KVA-Entwurf mit echten Preisen.

Bild dazu: Die KI (der Azubi) hat Teile angekreuzt. Hier sitzt der
Buchhalter: Er schaut JEDEN Preis selbst in der Preisliste nach und rechnet
die Summen. So kann die KI keinen Preis "erfinden".
"""

from sqlmodel import Session, select

from app.modelle import (Auftrag, Kostenvoranschlag, KVAPosition, Positionsart,
                         Preisposition, Werkstatt)


def zeilensumme_cent(position: KVAPosition) -> int:
    """Menge x Einzelpreis, auf ganze Cent gerundet."""
    return round(position.menge * position.einzelpreis_cent)


def mwst_berechnen(netto_cent: int, mwst_prozent: int) -> int:
    """UEBUNG: Mehrwertsteuer in Cent ausrechnen.

    Beispiel: netto 10000 Cent (100,00 EUR), 19 % -> 1900 Cent.
    Tipps stehen in tests/test_mwst.py.
    """
    netto = round(netto_cent * mwst_prozent/100)
    return netto  #

def summen_berechnen(positionen: list[KVAPosition], mwst_prozent: int) -> dict:
    """Rechnet netto, MwSt. und brutto (alles in Cent)."""
    netto = sum(zeilensumme_cent(p) for p in positionen)
    mwst = mwst_berechnen(netto, mwst_prozent)
    return {"netto_cent": netto, "mwst_cent": mwst, "brutto_cent": netto + mwst}


def entwurf_aus_vorschlag(session: Session, auftrag: Auftrag, vorschlag: dict,
                          quelle: str) -> Kostenvoranschlag:
    """Legt den KVA-Entwurf an. Preise kommen IMMER aus der Datenbank."""
    werkstatt = session.get(Werkstatt, auftrag.werkstatt_id)

    kva = Kostenvoranschlag(werkstatt_id=werkstatt.id, auftrag_id=auftrag.id, quelle=quelle)
    session.add(kva)
    session.commit()
    session.refresh(kva)

    # 1) Teile: nur, wenn die id wirklich in der Preisliste DIESER Werkstatt steht
    for teil in vorschlag.get("teile", []):
        preis = session.get(Preisposition, teil.get("preisposition_id"))
        if preis is None or preis.werkstatt_id != werkstatt.id:
            continue  # unbekanntes Teil -> ignorieren
        session.add(KVAPosition(
            werkstatt_id=werkstatt.id, kva_id=kva.id, art=preis.art,
            bezeichnung=preis.bezeichnung, menge=float(teil.get("menge", 1)),
            einheit=preis.einheit, einzelpreis_cent=preis.preis_cent,
            preisposition_id=preis.id,
        ))

    # 2) Arbeitszeit: Stunden von der KI, Preis = Stundensatz der Werkstatt
    for arbeit in vorschlag.get("arbeit", []):
        stunden = float(arbeit.get("stunden", 1))
        stunden = min(max(stunden, 0.1), 40)  # Unsinn wie -3 oder 500 Std abfangen
        session.add(KVAPosition(
            werkstatt_id=werkstatt.id, kva_id=kva.id, art=Positionsart.ARBEIT,
            bezeichnung=str(arbeit.get("bezeichnung", "Arbeitszeit")), menge=stunden,
            einheit="Std", einzelpreis_cent=werkstatt.stundensatz_cent,
        ))

    session.commit()
    return kva


def positionen_holen(session: Session, kva_id: int) -> list[KVAPosition]:
    return list(session.exec(select(KVAPosition).where(KVAPosition.kva_id == kva_id)).all())
