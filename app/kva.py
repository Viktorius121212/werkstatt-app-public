"""
Das Herzstueck: aus einem KI-Vorschlag wird ein KVA-Entwurf mit echten Preisen.

Bild dazu: Die KI (der Azubi) hat Teile angekreuzt. Hier sitzt der
Buchhalter: Er schaut JEDEN Preis selbst in der Preisliste nach und rechnet
die Summen. So kann die KI keinen Preis "erfinden".
"""

from decimal import ROUND_HALF_UP, Decimal

from sqlmodel import Session, select

from app.modelle import (Auftrag, Auftragsstatus, Kostenvoranschlag, KVAPosition, Positionsart,
                         Preisposition, Werkstatt)


def kaufmaennisch_runden(wert: Decimal) -> int:
    """Auf ganze Cent runden, ab ,5 immer AUF (wie im Laden und beim Finanzamt).

    Achtung: Pythons eingebautes round() rundet ,5 zur naechsten GERADEN Zahl
    ("Bankers Rounding"): round(1586.5) = 1586. Kaufmaennisch richtig ist 1587.
    """
    return int(wert.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def zeilensumme_cent(position: KVAPosition) -> int:
    """Menge x Einzelpreis, auf ganze Cent gerundet."""
    # str(): 1.1 als Kommazahl ist intern 1.1000000000000000888 - als Text genau 1.1
    return kaufmaennisch_runden(Decimal(str(position.menge)) * position.einzelpreis_cent)


def mwst_berechnen(netto_cent: int, mwst_prozent: int) -> int:
    """Mehrwertsteuer in Cent ausrechnen, kaufmaennisch gerundet.

    Beispiel: netto 8350 Cent (83,50 EUR), 19 % -> 1586,5 Cent -> 1587 Cent (15,87 EUR).
    """
    return kaufmaennisch_runden(Decimal(netto_cent) * mwst_prozent / 100)

def summen_berechnen(positionen: list[KVAPosition], mwst_prozent: int) -> dict:
    """Rechnet netto, MwSt. und brutto (alles in Cent)."""
    netto = sum(zeilensumme_cent(p) for p in positionen)
    mwst = mwst_berechnen(netto, mwst_prozent)
    return {"netto_cent": netto, "mwst_cent": mwst, "brutto_cent": netto + mwst}


def arbeit_position(werkstatt: Werkstatt, kva_id: int, bezeichnung: str,
                    stunden: float) -> KVAPosition:
    """Eine Zeile Arbeitszeit - in Stunden oder in AW, je nach Einstellung der Werkstatt."""
    if werkstatt.arbeitseinheit == "AW" and werkstatt.aw_preis_cent > 0:
        menge = max(1, round(stunden * werkstatt.aw_pro_stunde))  # 1,5 Std x 12 = 18 AW
        einheit, preis = "AW", werkstatt.aw_preis_cent
    else:
        menge, einheit, preis = stunden, "Std", werkstatt.stundensatz_cent
    return KVAPosition(werkstatt_id=werkstatt.id, kva_id=kva_id, art=Positionsart.ARBEIT,
                       bezeichnung=bezeichnung, menge=menge, einheit=einheit,
                       einzelpreis_cent=preis)


def preis_fehlt_position(werkstatt: Werkstatt, kva_id: int, eintrag: dict) -> KVAPosition | None:
    """Etwas, das laut Befund gebraucht wird, aber NICHT in der Preisliste steht.

    Statt es wegzulassen, kommt es als Zeile mit Preis 0 und dem Vermerk
    "Preis fehlt" in den Entwurf. Der Meister traegt den Preis nach.
    """
    bezeichnung = str(eintrag.get("bezeichnung") or "").strip()[:120]
    if not bezeichnung:
        return None
    art = Positionsart.ARBEIT if eintrag.get("art") == "arbeit" else Positionsart.TEIL
    try:
        menge = min(max(float(eintrag.get("menge", 1)), 0.1), 100)
    except (TypeError, ValueError):
        menge = 1
    return KVAPosition(werkstatt_id=werkstatt.id, kva_id=kva_id, art=art, bezeichnung=bezeichnung,
                       menge=menge, einheit="Std" if art == Positionsart.ARBEIT else "Stück",
                       einzelpreis_cent=0, preis_fehlt=True)


def positionen_aus_vorschlag(session: Session, werkstatt: Werkstatt, kva_id: int,
                             vorschlag: dict) -> list[KVAPosition]:
    """Macht aus dem Vorschlag der KI die Zeilen. Preise kommen IMMER aus der Datenbank."""
    zeilen = []
    # 1) Teile: nur, wenn die id wirklich in der Preisliste DIESER Werkstatt steht
    for teil in vorschlag.get("teile", []) or []:
        preis = session.get(Preisposition, teil.get("preisposition_id") or 0)
        if preis is None or preis.werkstatt_id != werkstatt.id or not preis.aktiv:
            # Unbekannte id: Hat die KI einen Namen dazugeschrieben, als "Preis fehlt" aufnehmen
            fehlt = preis_fehlt_position(werkstatt, kva_id, teil)
            if fehlt:
                zeilen.append(fehlt)
            continue
        try:
            menge = min(max(float(teil.get("menge", 1)), 0.1), 100)
        except (TypeError, ValueError):
            menge = 1
        zeilen.append(KVAPosition(
            werkstatt_id=werkstatt.id, kva_id=kva_id, art=preis.art,
            bezeichnung=preis.bezeichnung, menge=menge, einheit=preis.einheit,
            einzelpreis_cent=preis.preis_cent, preisposition_id=preis.id,
            artikelnummer=preis.artikelnummer,
        ))

    # 2) Arbeitszeit: Stunden von der KI, Preis = Stundensatz (oder AW-Preis) der Werkstatt
    for arbeit in vorschlag.get("arbeit", []) or []:
        try:
            stunden = float(arbeit.get("stunden", 1))
        except (TypeError, ValueError):
            stunden = 1.0
        stunden = min(max(stunden, 0.1), 40)  # Unsinn wie -3 oder 500 Std abfangen
        zeilen.append(arbeit_position(werkstatt, kva_id,
                                      str(arbeit.get("bezeichnung") or "Arbeitszeit")[:120], stunden))

    # 3) Was gebraucht wird, aber nicht in der Preisliste steht
    for eintrag in vorschlag.get("fehlt", []) or []:
        fehlt = preis_fehlt_position(werkstatt, kva_id, eintrag)
        if fehlt:
            zeilen.append(fehlt)
    return zeilen


def entwurf_aus_vorschlag(session: Session, auftrag: Auftrag, vorschlag: dict,
                          quelle: str) -> Kostenvoranschlag:
    """Legt den KVA-Entwurf an. Preise kommen IMMER aus der Datenbank."""
    werkstatt = session.get(Werkstatt, auftrag.werkstatt_id)

    kva = Kostenvoranschlag(werkstatt_id=werkstatt.id, auftrag_id=auftrag.id, quelle=quelle)
    session.add(kva)
    session.commit()
    session.refresh(kva)
    session.add_all(positionen_aus_vorschlag(session, werkstatt, kva.id, vorschlag))
    session.commit()
    return kva


def positionen_holen(session: Session, kva_id: int) -> list[KVAPosition]:
    return list(session.exec(select(KVAPosition).where(KVAPosition.kva_id == kva_id)).all())


def kva_ueberarbeiten(session: Session, alt: Kostenvoranschlag) -> Kostenvoranschlag:
    """Macht aus einem freigegebenen KVA eine neue Version zum Bearbeiten.

    Bild dazu: Das alte Blatt wird nicht radiert, sondern abgeheftet und mit
    "ersetzt" gestempelt. Der Meister bekommt eine Kopie als neuen Entwurf.
    Der alte Kundenlink zeigt danach nur noch "ersetzt durch neue Version".
    """
    neu = Kostenvoranschlag(
        werkstatt_id=alt.werkstatt_id, auftrag_id=alt.auftrag_id,
        mwst_prozent=alt.mwst_prozent, quelle=alt.quelle,
        version=alt.version + 1, vorgaenger_id=alt.id,
    )
    session.add(neu)
    session.commit()
    session.refresh(neu)
    for p in positionen_holen(session, alt.id):
        session.add(KVAPosition(
            werkstatt_id=p.werkstatt_id, kva_id=neu.id, art=p.art, bezeichnung=p.bezeichnung,
            menge=p.menge, einheit=p.einheit, einzelpreis_cent=p.einzelpreis_cent,
            preisposition_id=p.preisposition_id, artikelnummer=p.artikelnummer,
            preis_fehlt=p.preis_fehlt,
        ))
    alt.ersetzt_durch_id = neu.id
    alt.antwort_ungelesen = False
    auftrag = session.get(Auftrag, alt.auftrag_id)
    auftrag.status = Auftragsstatus.KVA_ERSTELLT
    session.add_all([alt, auftrag])
    session.commit()
    return neu
