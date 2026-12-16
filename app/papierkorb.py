"""
Der Papierkorb: Geloeschte Auftraege und KVA-Entwuerfe sind nicht sofort weg.

Bild dazu: Wie der Papierkorb am Schreibtisch. "Loeschen" wirft den Zettel nur
hinein (Feld geloescht_am wird gesetzt). 30 Tage lang kann man ihn wieder
herausholen. Danach leert sich der Korb von selbst (beim Oeffnen der Auftragsliste).
Der Chef kann auch sofort "endgueltig loeschen".

Geloescht werden duerfen nur Dinge, die der Kunde nie bekommen hat:
  - Auftraege ohne gesendeten KVA und ohne Rechnung
  - KVA-Entwuerfe
Alles andere wird storniert, nicht geloescht (Nachweis fuer Kunde und Finanzamt).
"""

from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException
from sqlmodel import Session, select

from app.kundenlink import jetzt
from app.kva import positionen_holen
from app.modelle import (Auftrag, AuftragAnwesenheit, Fahrzeug, Kostenvoranschlag, Kunde,
                         KVAAnwesenheit, KVAStatus, Nutzer, Rechnung)
from app.routen_kva import status_neu_berechnen

AUFBEWAHRUNG_TAGE = 30


def utc(zeit: datetime) -> datetime:
    """SQLite gibt Zeiten manchmal ohne Zeitzone zurueck: dann ist es UTC."""
    return zeit if zeit.tzinfo else zeit.replace(tzinfo=timezone.utc)


def endet_am(geloescht_am: datetime) -> datetime:
    return utc(geloescht_am) + timedelta(days=AUFBEWAHRUNG_TAGE)


# --- Auftraege ------------------------------------------------------------------------

def auftrag_loeschbar(session: Session, auftrag: Auftrag) -> bool:
    """Loeschen geht nur, solange der Kunde nichts bekommen hat und es keine Rechnung gibt."""
    gesendet = session.exec(select(Kostenvoranschlag.id).where(
        Kostenvoranschlag.auftrag_id == auftrag.id,
        Kostenvoranschlag.status != KVAStatus.ENTWURF)).first()
    rechnung = session.exec(select(Rechnung.id).where(Rechnung.auftrag_id == auftrag.id)).first()
    return gesendet is None and rechnung is None


def auftrag_in_papierkorb(session: Session, auftrag: Auftrag, nutzer: Nutzer) -> None:
    for a in session.exec(select(AuftragAnwesenheit).where(
            AuftragAnwesenheit.auftrag_id == auftrag.id)).all():
        session.delete(a)
    auftrag.geloescht_am = jetzt()
    auftrag.geloescht_von_id = nutzer.id
    auftrag.kva_in_arbeit_von_id = None
    auftrag.kva_in_arbeit_seit = None
    session.add(auftrag)
    session.commit()


def auftrag_wiederherstellen(session: Session, auftrag: Auftrag) -> None:
    auftrag.geloescht_am = None
    auftrag.geloescht_von_id = None
    session.add(auftrag)
    session.commit()


def auftrag_endgueltig_loeschen(session: Session, auftrag: Auftrag) -> None:
    """Wirklich weg: Auftrag, alle seine KVA-Entwuerfe und deren Zeilen."""
    if not auftrag_loeschbar(session, auftrag):  # Sicherheitsnetz, sollte nie passieren
        raise HTTPException(409, "Dieser Auftrag kann nicht gelöscht werden.")
    for kva in session.exec(select(Kostenvoranschlag).where(
            Kostenvoranschlag.auftrag_id == auftrag.id)
            .order_by(Kostenvoranschlag.id.desc())).all():
        _kva_ganz_entfernen(session, kva)
    for a in session.exec(select(AuftragAnwesenheit).where(
            AuftragAnwesenheit.auftrag_id == auftrag.id)).all():
        session.delete(a)
    session.flush()
    session.delete(auftrag)
    session.commit()


# --- KVA-Entwuerfe --------------------------------------------------------------------

def entwurf_wiederherstellen(session: Session, kva: Kostenvoranschlag) -> int:
    """Holt einen Entwurf aus dem Papierkorb. Gibt die Auftrags-Nr. zurueck.

    Geht nicht, wenn es inzwischen einen neueren KVA gibt (sonst haette der
    Auftrag zwei "aktuelle" Kostenvoranschlaege).
    """
    auftrag = session.get(Auftrag, kva.auftrag_id)
    if auftrag.geloescht_am is not None:
        raise HTTPException(409, "Der ganze Auftrag liegt im Papierkorb. "
                                 "Bitte erst den Auftrag wiederherstellen.")
    aktuell = session.exec(select(Kostenvoranschlag).where(
        Kostenvoranschlag.auftrag_id == auftrag.id,
        Kostenvoranschlag.ersetzt_durch_id == None,  # noqa: E711
        Kostenvoranschlag.geloescht_am == None)  # noqa: E711
        .order_by(Kostenvoranschlag.id.desc())).first()
    erlaubt = (aktuell is None and kva.vorgaenger_id is None) or \
              (aktuell is not None and aktuell.id == kva.vorgaenger_id)
    if not erlaubt:
        raise HTTPException(409, "Inzwischen gibt es einen neueren Kostenvoranschlag für diesen "
                                 "Auftrag. Dieser Entwurf kann deshalb nicht wiederhergestellt werden.")
    if aktuell is not None:  # war eine Ueberarbeitung: die alte Version ist wieder "ersetzt"
        aktuell.ersetzt_durch_id = kva.id
        session.add(aktuell)
    kva.geloescht_am = None
    kva.geloescht_von_id = None
    session.add(kva)
    session.flush()
    status_neu_berechnen(session, auftrag)
    session.commit()
    return auftrag.id


def _kva_ganz_entfernen(session: Session, kva: Kostenvoranschlag) -> None:
    for p in positionen_holen(session, kva.id):
        session.delete(p)
    for a in session.exec(select(KVAAnwesenheit).where(KVAAnwesenheit.kva_id == kva.id)).all():
        session.delete(a)
    # Spaetere Versionen, die auf diesen Entwurf zeigen, nicht ins Leere zeigen lassen
    for spaeter in session.exec(select(Kostenvoranschlag).where(
            Kostenvoranschlag.vorgaenger_id == kva.id)).all():
        spaeter.vorgaenger_id = None
        session.add(spaeter)
    session.flush()
    session.delete(kva)
    session.flush()


def entwurf_endgueltig_loeschen(session: Session, kva: Kostenvoranschlag) -> None:
    if kva.geloescht_am is None or kva.status != KVAStatus.ENTWURF:
        raise HTTPException(409, "Nur Entwürfe aus dem Papierkorb können endgültig gelöscht werden.")
    _kva_ganz_entfernen(session, kva)
    session.commit()


# --- Den Korb anzeigen und automatisch leeren -----------------------------------------

def aufraeumen(session: Session, werkstatt_id: int, jetzt_zeit: Optional[datetime] = None) -> int:
    """Loescht alles, was laenger als 30 Tage im Papierkorb liegt. Gibt die Anzahl zurueck."""
    grenze = (jetzt_zeit or jetzt()) - timedelta(days=AUFBEWAHRUNG_TAGE)
    anzahl = 0
    for auftrag in session.exec(select(Auftrag).where(
            Auftrag.werkstatt_id == werkstatt_id, Auftrag.geloescht_am != None)).all():  # noqa: E711
        if utc(auftrag.geloescht_am) < grenze and auftrag_loeschbar(session, auftrag):
            auftrag_endgueltig_loeschen(session, auftrag)
            anzahl += 1
    for kva in session.exec(select(Kostenvoranschlag).where(
            Kostenvoranschlag.werkstatt_id == werkstatt_id,
            Kostenvoranschlag.geloescht_am != None)).all():  # noqa: E711
        if utc(kva.geloescht_am) < grenze:
            entwurf_endgueltig_loeschen(session, kva)
            anzahl += 1
    return anzahl


def inhalt(session: Session, werkstatt_id: int, namen: dict[int, str]) -> list[dict]:
    """Alles im Papierkorb, zuletzt Geloeschtes zuerst. Ein Eintrag pro Auftrag oder Entwurf."""
    eintraege = []
    for auftrag in session.exec(select(Auftrag).where(
            Auftrag.werkstatt_id == werkstatt_id, Auftrag.geloescht_am != None)).all():  # noqa: E711
        eintraege.append({"art": "auftrag", "id": auftrag.id, "auftrag": auftrag,
                          "geloescht_am": utc(auftrag.geloescht_am),
                          "von": namen.get(auftrag.geloescht_von_id, "")})
    for kva in session.exec(select(Kostenvoranschlag).where(
            Kostenvoranschlag.werkstatt_id == werkstatt_id,
            Kostenvoranschlag.geloescht_am != None)).all():  # noqa: E711
        auftrag = session.get(Auftrag, kva.auftrag_id)
        if auftrag.geloescht_am is not None:
            continue  # steckt schon im geloeschten Auftrag
        eintraege.append({"art": "kva", "id": kva.id, "kva": kva, "auftrag": auftrag,
                          "geloescht_am": utc(kva.geloescht_am),
                          "von": namen.get(kva.geloescht_von_id, "")})
    for e in eintraege:
        fahrzeug = session.get(Fahrzeug, e["auftrag"].fahrzeug_id)
        e["fahrzeug"] = fahrzeug
        e["kunde"] = session.get(Kunde, fahrzeug.kunde_id)
        e["endet_am"] = endet_am(e["geloescht_am"])
    eintraege.sort(key=lambda e: e["geloescht_am"], reverse=True)
    return eintraege
