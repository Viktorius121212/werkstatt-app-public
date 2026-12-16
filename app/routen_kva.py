"""
Die "Schalter" (API-Endpunkte) fuer den Kostenvoranschlag.

Bild dazu: Jeder Endpunkt ist ein Schalter am Tresen. Die Meister-Oberflaeche
(Baustein 3) geht spaeter genau an diese Schalter. Jetzt kannst du sie schon
unter http://127.0.0.1:8000/docs ausprobieren.
"""

import re
from datetime import timedelta, timezone
from difflib import SequenceMatcher
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import update
from sqlmodel import Session, SQLModel, select

from app import fehlerprotokoll
from app.anmeldung import aktuelle_werkstatt, aktueller_nutzer, anzeigename
from app.datenbank import hole_session
from app.ki import KI_AKTIV, KI_TIMEOUT_SEKUNDEN, hole_ki
from app.kundenlink import jetzt, token_erzeugen
from app.kva import (entwurf_aus_vorschlag, kva_ueberarbeiten, positionen_aus_vorschlag,
                     positionen_holen, summen_berechnen)
from app.modelle import (Auftrag, AuftragAnwesenheit, Auftragsstatus, Kostenvoranschlag, KVAPosition,
                         KundenEntscheidung, KVAAnwesenheit, KVAStatus, Nutzer, Positionsart,
                         Preisposition, Werkstatt)

# Alle Schalter hier brauchen einen Login (Baustein 6)
router = APIRouter(tags=["Kostenvoranschlag"], dependencies=[Depends(aktueller_nutzer)])


# --- Was man an die Schalter schicken darf (Formulare) ---------------------

class BefundEingabe(SQLModel):
    befund: Optional[str] = None  # leer = Befund aus dem Auftrag nehmen


class PositionNeu(SQLModel):
    art: Positionsart = Positionsart.TEIL
    bezeichnung: str = ""  # leer erlaubt: der Meister tippt sie gleich ein
    menge: float = 1
    einheit: str = "Stück"
    einzelpreis_cent: int = 0
    artikelnummer: Optional[str] = None
    # Aus der Preisliste gewaehlt? Dann kommen Bezeichnung, Preis usw. von dort
    preisposition_id: Optional[int] = None


class PositionAenderung(SQLModel):
    """Alles optional: Nur was mitgeschickt wird, wird geaendert."""
    bezeichnung: Optional[str] = None
    menge: Optional[float] = None
    einheit: Optional[str] = None
    einzelpreis_cent: Optional[int] = None
    artikelnummer: Optional[str] = None
    # "Aus Preisliste waehlen": Bezeichnung, Preis, Einheit, Art.-Nr. von dort uebernehmen
    preisposition_id: Optional[int] = None


# --- Hilfsfunktionen --------------------------------------------------------

def kva_anzeigen(session: Session, kva: Kostenvoranschlag) -> dict:
    """KVA + Positionen + Summen in einem Paket."""
    positionen = positionen_holen(session, kva.id)
    # model_dump: gleich in einfache Dicts umwandeln (die Datenbank-Objekte
    # koennten sonst nach einem spaeteren commit "vergessen" sein)
    return {**kva.model_dump(), "positionen": [p.model_dump() for p in positionen],
            **summen_berechnen(positionen, kva.mwst_prozent)}


def hole_kva_oder_404(session: Session, kva_id: int, werkstatt: Werkstatt) -> Kostenvoranschlag:
    """KVA holen, aber NUR wenn er zur eigenen Werkstatt gehoert (sonst 404)."""
    kva = session.get(Kostenvoranschlag, kva_id)
    if kva is None or kva.werkstatt_id != werkstatt.id:
        raise HTTPException(404, "KVA nicht gefunden")
    return kva


def stand_hochzaehlen(session: Session, kva: Kostenvoranschlag, erwartet: Optional[int],
                      nutzer: Nutzer) -> None:
    """Schutz, wenn zwei Leute gleichzeitig denselben KVA bearbeiten.

    Bild dazu: Am KVA haengt ein Zaehler ("Stand"). Wer aendert, sagt dazu, welchen
    Stand er auf dem Bildschirm hat. Die Datenbank zaehlt nur hoch, wenn der Stand
    noch stimmt - in EINEM Schritt, sodass nichts dazwischenkommen kann.
    Hat inzwischen jemand anders geaendert, kommt eine Meldung statt still zu ueberschreiben.

    erwartet=None heisst: ohne Pruefung (z. B. Aufrufe ueber die API-Doku).
    """
    bedingungen = [Kostenvoranschlag.id == kva.id]
    if erwartet is not None:
        bedingungen.append(Kostenvoranschlag.stand == erwartet)
    ergebnis = session.execute(
        update(Kostenvoranschlag).where(*bedingungen)
        .values(stand=Kostenvoranschlag.stand + 1, geaendert_von_id=nutzer.id)
        .execution_options(synchronize_session=False)
    )
    if ergebnis.rowcount == 0:
        session.rollback()
        session.refresh(kva)
        wer = anzeigename(session.get(Nutzer, kva.geaendert_von_id)) if kva.geaendert_von_id else ""
        raise HTTPException(409, f"{wer or 'Jemand'} hat diesen KVA inzwischen geändert. "
                                 "Bitte Seite neu laden, dann siehst du den neuen Stand.")


def preis_der_werkstatt(session: Session, preis_id: int, werkstatt_id: int) -> Preisposition:
    preis = session.get(Preisposition, preis_id)
    if preis is None or preis.werkstatt_id != werkstatt_id or not preis.aktiv:
        raise HTTPException(404, "Diesen Eintrag gibt es in der Preisliste nicht (mehr).")
    return preis


def preis_uebernehmen(position: KVAPosition, preis: Preisposition) -> None:
    """Zeile bekommt Bezeichnung, Preis usw. aus der Preisliste. Die Menge bleibt."""
    position.bezeichnung = preis.bezeichnung
    position.art = preis.art
    position.einheit = preis.einheit
    position.einzelpreis_cent = preis.preis_cent
    position.artikelnummer = preis.artikelnummer
    position.preisposition_id = preis.id
    position.preis_fehlt = False


def nur_im_entwurf(kva: Kostenvoranschlag) -> None:
    if kva.geloescht_am is not None:
        raise HTTPException(409, "Dieser Entwurf liegt im Papierkorb. Erst wiederherstellen, "
                                 "dann kann er geändert werden.")
    if kva.status != KVAStatus.ENTWURF:
        raise HTTPException(409, "Dieser KVA wurde schon an den Kunden gesendet und kann "
                                 "nicht mehr geändert werden. Bitte Seite neu laden.")


# --- Die Schalter -----------------------------------------------------------

# So lange darf die KI hoechstens brauchen (+1 Minute Puffer); danach gilt die Sperre als vergessen
KVA_SPERRE_MINUTEN = KI_TIMEOUT_SEKUNDEN // 60 + 2


class KVAGibtEsSchon(HTTPException):
    """Fuer den Auftrag gibt es schon einen Entwurf -> den bitte weiter bearbeiten."""

    def __init__(self, kva_id: int):
        super().__init__(409, f"Für diesen Auftrag gibt es schon einen Entwurf (KVA {kva_id}).")
        self.kva_id = kva_id


def offener_entwurf(session: Session, auftrag_id: int) -> Optional[Kostenvoranschlag]:
    return session.exec(select(Kostenvoranschlag).where(
        Kostenvoranschlag.auftrag_id == auftrag_id,
        Kostenvoranschlag.geloescht_am == None,  # noqa: E711  (Papierkorb zaehlt nicht)
        Kostenvoranschlag.status == KVAStatus.ENTWURF)).first()


def wer_erstellt_gerade(session: Session, auftrag: Auftrag) -> Optional[Nutzer]:
    """Wer hat gerade "KVA erstellen" gedrueckt und wartet auf die KI? (sonst None)"""
    if auftrag.kva_in_arbeit_von_id is None or auftrag.kva_in_arbeit_seit is None:
        return None
    seit = auftrag.kva_in_arbeit_seit
    seit = seit if seit.tzinfo else seit.replace(tzinfo=timezone.utc)
    if seit < jetzt() - timedelta(minutes=KVA_SPERRE_MINUTEN):
        return None
    return session.get(Nutzer, auftrag.kva_in_arbeit_von_id)


def kva_sperre_holen(session: Session, auftrag: Auftrag, nutzer: Nutzer) -> None:
    """Setzt "Hans erstellt gerade einen KVA" - in EINEM Schritt in der Datenbank.

    Bild dazu: Ein Schild an der Tuer "Besetzt". Wer zuerst kommt, haengt es hin;
    der Zweite sieht es und wartet. Das Aufhaengen ist ein einziger UPDATE-Befehl mit
    Bedingung "nur wenn noch kein Schild haengt", so koennen nicht zwei gleichzeitig.
    """
    grenze = jetzt() - timedelta(minutes=KVA_SPERRE_MINUTEN)
    ergebnis = session.execute(
        update(Auftrag)
        .where(Auftrag.id == auftrag.id,
               (Auftrag.kva_in_arbeit_von_id == None) | (Auftrag.kva_in_arbeit_seit < grenze))  # noqa: E711
        .values(kva_in_arbeit_von_id=nutzer.id, kva_in_arbeit_seit=jetzt())
        .execution_options(synchronize_session=False)
    )
    session.commit()  # sofort sichtbar machen, die KI braucht ja eine Weile
    if ergebnis.rowcount == 0:
        session.refresh(auftrag)
        wer = anzeigename(wer_erstellt_gerade(session, auftrag)) or "Jemand"
        raise HTTPException(409, f"{wer} erstellt gerade einen KVA für diesen Auftrag. "
                                 "Bitte einen Moment warten.")


def kva_sperre_loesen(session: Session, auftrag_id: int) -> None:
    session.rollback()  # falls vorher etwas schiefging
    session.execute(update(Auftrag).where(Auftrag.id == auftrag_id)
                    .values(kva_in_arbeit_von_id=None, kva_in_arbeit_seit=None)
                    .execution_options(synchronize_session=False))
    session.commit()


@router.post("/auftraege/{auftrag_id}/kva")
def kva_aus_befund_erzeugen(auftrag_id: int, eingabe: BefundEingabe,
                            session: Session = Depends(hole_session),
                            ki=Depends(hole_ki),
                            werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                            nutzer: Nutzer = Depends(aktueller_nutzer)):
    """Befund -> KI-Vorschlag -> KVA-Entwurf mit Preisen aus der Preisliste.

    Gibt es schon einen Entwurf, oder erstellt gerade jemand anders einen,
    kommt Fehler 409 statt eines zweiten KVA.
    """
    auftrag = session.get(Auftrag, auftrag_id)
    if auftrag is None or auftrag.werkstatt_id != werkstatt.id:
        raise HTTPException(404, "Auftrag nicht gefunden")
    if auftrag.status == Auftragsstatus.STORNIERT:
        raise HTTPException(409, "Der Auftrag ist storniert.")
    if auftrag.geloescht_am is not None:
        raise HTTPException(409, "Der Auftrag liegt im Papierkorb.")
    befund = eingabe.befund or auftrag.befund
    if not befund.strip():
        raise HTTPException(400, "Befund ist leer")

    kva_sperre_holen(session, auftrag, nutzer)
    try:
        return kva_mit_sperre_erzeugen(session, auftrag, befund, ki)
    finally:
        kva_sperre_loesen(session, auftrag_id)


def kva_mit_sperre_erzeugen(session: Session, auftrag: Auftrag, befund: str, ki) -> dict:
    # Erst NACH dem Schild pruefen, sonst koennten zwei gleichzeitig "kein Entwurf" sehen
    entwurf = offener_entwurf(session, auftrag.id)
    if entwurf is not None:
        raise KVAGibtEsSchon(entwurf.id)
    session.refresh(auftrag)
    auftrag.befund = befund

    preisliste = session.exec(
        select(Preisposition).where(Preisposition.werkstatt_id == auftrag.werkstatt_id,
                                    Preisposition.aktiv == True)  # noqa: E712 (nur aktive Preise)
    ).all()
    vorschlag, quelle = ki(auftrag.befund, preisliste)
    fehlerprotokoll.speichern(session, auftrag.werkstatt_id)  # falls die KI nicht wollte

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
def position_hinzufuegen(kva_id: int, neu: PositionNeu, stand: Optional[int] = None,
                         session: Session = Depends(hole_session),
                         werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                         nutzer: Nutzer = Depends(aktueller_nutzer)):
    kva = hole_kva_oder_404(session, kva_id, werkstatt)
    nur_im_entwurf(kva)
    preis = preis_der_werkstatt(session, neu.preisposition_id, kva.werkstatt_id) \
        if neu.preisposition_id else None
    stand_hochzaehlen(session, kva, stand, nutzer)
    position = KVAPosition(werkstatt_id=kva.werkstatt_id, kva_id=kva.id,
                           **neu.model_dump(exclude={"preisposition_id"}))
    if preis:
        preis_uebernehmen(position, preis)
    session.add(position)
    session.commit()
    return kva_anzeigen(session, kva)


@router.patch("/kva/{kva_id}/positionen/{position_id}")
def position_aendern(kva_id: int, position_id: int, aenderung: PositionAenderung,
                     stand: Optional[int] = None,
                     session: Session = Depends(hole_session),
                     werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                     nutzer: Nutzer = Depends(aktueller_nutzer)):
    kva = hole_kva_oder_404(session, kva_id, werkstatt)
    nur_im_entwurf(kva)
    position = session.get(KVAPosition, position_id)
    if position is None or position.kva_id != kva.id:
        raise HTTPException(404, "Position nicht gefunden")
    preis = preis_der_werkstatt(session, aenderung.preisposition_id, kva.werkstatt_id) \
        if aenderung.preisposition_id else None
    stand_hochzaehlen(session, kva, stand, nutzer)
    position = session.get(KVAPosition, position_id)
    # exclude_unset: nur die Felder, die wirklich mitgeschickt wurden
    for feld, wert in aenderung.model_dump(exclude_unset=True, exclude={"preisposition_id"}).items():
        setattr(position, feld, wert)
    if aenderung.einzelpreis_cent:  # Preis eingetragen -> fehlt nicht mehr
        position.preis_fehlt = False
    if preis:
        preis_uebernehmen(position, preis)
    session.add(position)
    session.commit()
    return kva_anzeigen(session, kva)


@router.delete("/kva/{kva_id}/positionen/{position_id}")
def position_loeschen(kva_id: int, position_id: int, stand: Optional[int] = None,
                      session: Session = Depends(hole_session),
                      werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                      nutzer: Nutzer = Depends(aktueller_nutzer)):
    kva = hole_kva_oder_404(session, kva_id, werkstatt)
    nur_im_entwurf(kva)
    position = session.get(KVAPosition, position_id)
    if position is None or position.kva_id != kva.id:
        raise HTTPException(404, "Position nicht gefunden")
    stand_hochzaehlen(session, kva, stand, nutzer)
    position = session.get(KVAPosition, position_id)
    session.delete(position)
    session.commit()
    return kva_anzeigen(session, kva)


def freigeben_vorbereiten(session: Session, kva: Kostenvoranschlag, stand: Optional[int],
                          nutzer: Nutzer) -> None:
    """Prueft alles und setzt Entwurf -> freigegeben (mit Kundenlink). OHNE commit:
    So kann "per E-Mail senden" alles wieder zuruecknehmen, wenn die E-Mail nicht rausgeht."""
    nur_im_entwurf(kva)
    positionen = positionen_holen(session, kva.id)
    if not positionen:
        raise HTTPException(409, "Der Kostenvoranschlag hat noch keine Zeilen.")
    if any(not (p.bezeichnung or "").strip() for p in positionen):
        raise HTTPException(409, "Bei einer Zeile fehlt noch die Bezeichnung.")
    ohne_preis = [p.bezeichnung for p in positionen if p.preis_fehlt]
    if ohne_preis:
        raise HTTPException(409, "Bitte erst den Preis eintragen bei: " + ", ".join(ohne_preis))
    auftrag = session.get(Auftrag, kva.auftrag_id)
    if auftrag.status == Auftragsstatus.STORNIERT:
        raise HTTPException(409, "Der Auftrag ist storniert.")
    stand_hochzaehlen(session, kva, stand, nutzer)
    kva.status = KVAStatus.FREIGEGEBEN
    kva.kunden_token = token_erzeugen()
    auftrag.status = Auftragsstatus.GESENDET
    session.add(auftrag)
    session.add(kva)


@router.post("/kva/{kva_id}/freigeben")
def kva_freigeben(kva_id: int, stand: Optional[int] = None,
                  session: Session = Depends(hole_session),
                  werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                  nutzer: Nutzer = Depends(aktueller_nutzer)):
    """Meister ist fertig: Entwurf -> freigegeben. Danach keine Aenderungen mehr.

    Gleichzeitig bekommt der KVA seinen geheimen Kundenlink (Baustein 4).
    """
    kva = hole_kva_oder_404(session, kva_id, werkstatt)
    freigeben_vorbereiten(session, kva, stand, nutzer)
    session.commit()
    session.refresh(kva)
    return kva_anzeigen(session, kva)


# --- Preisliste: suchen und fehlende Preise nachtragen ------------------------------

def vergleichstext(text: Optional[str]) -> str:
    """'Rücklicht-Birne  (links)' -> 'rücklichtbirnelinks' (zum Vergleichen)"""
    return re.sub(r"[^0-9a-zäöüß]", "", (text or "").lower())


@router.get("/preisliste/suche")
def preisliste_suche(q: str = "", session: Session = Depends(hole_session),
                     werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
    """Fuer "Aus Preisliste waehlen": passende Eintraege (Name oder Artikelnummer)."""
    woerter = [vergleichstext(w) for w in q.split() if vergleichstext(w)]
    treffer = []
    for p in session.exec(select(Preisposition).where(
            Preisposition.werkstatt_id == werkstatt.id, Preisposition.aktiv == True)  # noqa: E712
            .order_by(Preisposition.bezeichnung)).all():
        text = vergleichstext(p.bezeichnung) + " " + vergleichstext(p.artikelnummer)
        if all(w in text for w in woerter):
            treffer.append({"id": p.id, "bezeichnung": p.bezeichnung, "preis_cent": p.preis_cent,
                            "einheit": p.einheit, "artikelnummer": p.artikelnummer,
                            "art": p.art.value})
        if len(treffer) >= 30:
            break
    return {"treffer": treffer}


def passender_preis(position: KVAPosition, preise: list[Preisposition]) -> Optional[Preisposition]:
    """Sucht fuer eine "Preis fehlt"-Zeile den Eintrag in der Preisliste.

    1) gleiche Artikelnummer  2) gleicher Name  3) sehr aehnlicher Name, aber nur,
    wenn es genau EINEN guten Treffer gibt (sonst lieber nichts als etwas Falsches).
    """
    artnr = vergleichstext(position.artikelnummer)
    if artnr:
        for p in preise:
            if vergleichstext(p.artikelnummer) == artnr:
                return p
    name = vergleichstext(position.bezeichnung)
    if not name:
        return None
    for p in preise:
        if vergleichstext(p.bezeichnung) == name:
            return p
    gute = []
    for p in preise:
        anderer = vergleichstext(p.bezeichnung)
        if not anderer:
            continue
        aehnlich = SequenceMatcher(None, name, anderer).ratio()
        enthalten = min(len(name), len(anderer)) >= 5 and (name in anderer or anderer in name)
        if aehnlich >= 0.8 or enthalten:
            gute.append(p)
    return gute[0] if len(gute) == 1 else None


@router.post("/kva/{kva_id}/preise-zuordnen")
def preise_zuordnen(kva_id: int, stand: Optional[int] = None,
                    session: Session = Depends(hole_session),
                    werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                    nutzer: Nutzer = Depends(aktueller_nutzer)):
    """Die Preisliste wurde ergaenzt: fehlende Preise jetzt automatisch eintragen."""
    kva = hole_kva_oder_404(session, kva_id, werkstatt)
    nur_im_entwurf(kva)
    preise = session.exec(select(Preisposition).where(
        Preisposition.werkstatt_id == werkstatt.id, Preisposition.aktiv == True)).all()  # noqa: E712
    fehlend = [p for p in positionen_holen(session, kva.id) if p.preis_fehlt]
    gefunden = [(p, passender_preis(p, preise)) for p in fehlend]
    gefunden = [(p, preis) for p, preis in gefunden if preis is not None]
    if gefunden:
        stand_hochzaehlen(session, kva, stand, nutzer)
        for position, preis in gefunden:
            position = session.get(KVAPosition, position.id)
            preis_uebernehmen(position, preis)
            session.add(position)
        session.commit()
    return {**kva_anzeigen(session, kva), "zugeordnet": len(gefunden),
            "noch_offen": len(fehlend) - len(gefunden)}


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


def entwurf_loeschen(session: Session, kva: Kostenvoranschlag,
                     nutzer: Optional[Nutzer] = None) -> int:
    """Legt einen Entwurf in den Papierkorb (nur solange er nie beim Kunden war).
    Gibt die Auftrags-Nr. zurueck.

    War es die Ueberarbeitung eines abgelehnten KVA, gilt danach wieder der alte
    (und der Auftrag steht wieder auf "abgelehnt"). Ganz geloescht wird erst nach
    30 Tagen (siehe papierkorb.py).
    """
    nur_im_entwurf(kva)
    auftrag = session.get(Auftrag, kva.auftrag_id)
    for a in session.exec(select(KVAAnwesenheit).where(KVAAnwesenheit.kva_id == kva.id)).all():
        session.delete(a)
    if kva.vorgaenger_id:
        alt = session.get(Kostenvoranschlag, kva.vorgaenger_id)
        alt.ersetzt_durch_id = None
        session.add(alt)
    kva.geloescht_am = jetzt()
    kva.geloescht_von_id = nutzer.id if nutzer else None
    session.add(kva)
    session.flush()
    status_neu_berechnen(session, auftrag)
    session.commit()
    return auftrag.id


def status_neu_berechnen(session: Session, auftrag: Auftrag) -> None:
    """Nach Loeschen/Wiederherstellen eines Entwurfs. Storniert bleibt storniert."""
    if auftrag.status in (Auftragsstatus.STORNIERT, Auftragsstatus.ERLEDIGT,
                          Auftragsstatus.ABGERECHNET):
        return
    auftrag.status = auftragsstatus_nach_kvas(session, auftrag)
    session.add(auftrag)


def auftragsstatus_nach_kvas(session: Session, auftrag: Auftrag) -> Auftragsstatus:
    """Welcher Status passt zum Auftrag, wenn man nur auf seine (verbliebenen) KVAs schaut?"""
    aktuell = session.exec(select(Kostenvoranschlag).where(
        Kostenvoranschlag.auftrag_id == auftrag.id, Kostenvoranschlag.ersetzt_durch_id == None,  # noqa: E711
        Kostenvoranschlag.geloescht_am == None)  # noqa: E711
        .order_by(Kostenvoranschlag.id.desc())).first()
    if aktuell is None:
        return Auftragsstatus.OFFEN
    if aktuell.status == KVAStatus.ENTWURF:
        return Auftragsstatus.KVA_ERSTELLT
    if aktuell.kunde_entscheidung == KundenEntscheidung.ANGENOMMEN:
        return Auftragsstatus.FREIGEGEBEN
    if aktuell.kunde_entscheidung == KundenEntscheidung.ABGELEHNT:
        return Auftragsstatus.ABGELEHNT
    return Auftragsstatus.GESENDET


@router.delete("/kva/{kva_id}")
def kva_loeschen(kva_id: int, session: Session = Depends(hole_session),
                 werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                 nutzer: Nutzer = Depends(aktueller_nutzer)):
    """Entwurf in den Papierkorb. Gesendete KVAs bleiben (der Kunde hat sie ja gesehen)."""
    kva = hole_kva_oder_404(session, kva_id, werkstatt)
    return {"auftrag_id": entwurf_loeschen(session, kva, nutzer)}


def neu_mit_ki(session: Session, kva: Kostenvoranschlag, ki, nutzer: Nutzer) -> bool:
    """Den Entwurf noch einmal mit KI erstellen (wenn die KI vorher nicht erreichbar war).

    Klappt es, werden die Zeilen ersetzt. Klappt es wieder nicht, bleibt alles, wie es war.
    Gibt True zurueck, wenn die KI diesmal geantwortet hat.
    """
    nur_im_entwurf(kva)
    auftrag = session.get(Auftrag, kva.auftrag_id)
    kva_sperre_holen(session, auftrag, nutzer)
    try:
        preisliste = session.exec(
            select(Preisposition).where(Preisposition.werkstatt_id == kva.werkstatt_id,
                                        Preisposition.aktiv == True)  # noqa: E712
        ).all()
        vorschlag, quelle = ki(auftrag.befund, preisliste)
        fehlerprotokoll.speichern(session, kva.werkstatt_id, nutzer.id)
        if quelle != "ki":
            return False
        session.refresh(kva)
        nur_im_entwurf(kva)  # inzwischen von jemand anders gesendet?
        stand_hochzaehlen(session, kva, None, nutzer)
        for p in positionen_holen(session, kva.id):
            session.delete(p)
        werkstatt = session.get(Werkstatt, kva.werkstatt_id)
        session.add_all(positionen_aus_vorschlag(session, werkstatt, kva.id, vorschlag))
        kva.quelle = "ki"
        session.add(kva)
        session.commit()
        return True
    finally:
        kva_sperre_loesen(session, auftrag.id)


# --- Wer hat den KVA gerade offen? -------------------------------------------------

ANWESEND_MINUTEN = 2  # wer sich so lange nicht gemeldet hat, gilt als "weg"


def andere_bearbeiter(session: Session, kva: Kostenvoranschlag, nutzer: Nutzer) -> list[str]:
    """Namen der ANDEREN Leute, die diesen KVA in den letzten 2 Minuten offen hatten."""
    grenze = jetzt() - timedelta(minutes=ANWESEND_MINUTEN)
    namen = []
    for a in session.exec(select(KVAAnwesenheit).where(KVAAnwesenheit.kva_id == kva.id)).all():
        zuletzt = a.zuletzt if a.zuletzt.tzinfo else a.zuletzt.replace(tzinfo=timezone.utc)
        if a.nutzer_id != nutzer.id and zuletzt >= grenze:
            namen.append(anzeigename(session.get(Nutzer, a.nutzer_id)))
    return namen


def anwesenheit_melden(session: Session, kva: Kostenvoranschlag, nutzer: Nutzer) -> None:
    eintrag = session.exec(select(KVAAnwesenheit).where(
        KVAAnwesenheit.kva_id == kva.id, KVAAnwesenheit.nutzer_id == nutzer.id)).first()
    if eintrag is None:
        eintrag = KVAAnwesenheit(kva_id=kva.id, nutzer_id=nutzer.id)
    eintrag.zuletzt = jetzt()
    session.add(eintrag)
    session.commit()


@router.post("/kva/{kva_id}/anwesend")
def kva_anwesend(kva_id: int, session: Session = Depends(hole_session),
                 werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                 nutzer: Nutzer = Depends(aktueller_nutzer)):
    """Die KVA-Seite meldet sich alle 15 Sekunden: "Ich habe ihn noch offen".

    Antwort: wer sonst gerade dran ist, und der aktuelle Stand (hat jemand geaendert?).
    """
    kva = hole_kva_oder_404(session, kva_id, werkstatt)
    anwesenheit_melden(session, kva, nutzer)
    geaendert_von = session.get(Nutzer, kva.geaendert_von_id) if kva.geaendert_von_id else None
    return {"andere": andere_bearbeiter(session, kva, nutzer), "stand": kva.stand,
            "geaendert_von": anzeigename(geaendert_von), "status": kva.status.value}


@router.post("/kva/{kva_id}/verlassen")
def kva_verlassen(kva_id: int, session: Session = Depends(hole_session),
                  werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                  nutzer: Nutzer = Depends(aktueller_nutzer)):
    """Seite wird geschlossen: nicht mehr als "bearbeitet gerade" anzeigen."""
    kva = hole_kva_oder_404(session, kva_id, werkstatt)
    for a in session.exec(select(KVAAnwesenheit).where(
            KVAAnwesenheit.kva_id == kva.id, KVAAnwesenheit.nutzer_id == nutzer.id)).all():
        session.delete(a)
    session.commit()
    return {"ok": True}


# --- Wer hat den Auftrag gerade offen? ----------------------------------------------

def frisch(zuletzt) -> bool:
    zuletzt = zuletzt if zuletzt.tzinfo else zuletzt.replace(tzinfo=timezone.utc)
    return zuletzt >= jetzt() - timedelta(minutes=ANWESEND_MINUTEN)


def wer_hat_auftrag_offen(session: Session, auftrag: Auftrag, nutzer: Nutzer) -> list[str]:
    """Namen der ANDEREN, die den Auftrag oder einen seiner KVAs gerade offen haben."""
    ids = set()
    for a in session.exec(select(AuftragAnwesenheit).where(
            AuftragAnwesenheit.auftrag_id == auftrag.id)).all():
        if a.nutzer_id != nutzer.id and frisch(a.zuletzt):
            ids.add(a.nutzer_id)
    for a in session.exec(select(KVAAnwesenheit).join(
            Kostenvoranschlag, Kostenvoranschlag.id == KVAAnwesenheit.kva_id).where(
            Kostenvoranschlag.auftrag_id == auftrag.id)).all():
        if a.nutzer_id != nutzer.id and frisch(a.zuletzt):
            ids.add(a.nutzer_id)
    return sorted(anzeigename(session.get(Nutzer, i)) for i in ids)


def auftrag_anwesenheit_melden(session: Session, auftrag: Auftrag, nutzer: Nutzer) -> None:
    eintrag = session.exec(select(AuftragAnwesenheit).where(
        AuftragAnwesenheit.auftrag_id == auftrag.id,
        AuftragAnwesenheit.nutzer_id == nutzer.id)).first()
    if eintrag is None:
        eintrag = AuftragAnwesenheit(auftrag_id=auftrag.id, nutzer_id=nutzer.id)
    eintrag.zuletzt = jetzt()
    session.add(eintrag)
    session.commit()


def hole_auftrag_der_werkstatt(session: Session, auftrag_id: int, werkstatt: Werkstatt) -> Auftrag:
    auftrag = session.get(Auftrag, auftrag_id)
    if auftrag is None or auftrag.werkstatt_id != werkstatt.id:
        raise HTTPException(404, "Auftrag nicht gefunden")
    return auftrag


@router.post("/auftraege/{auftrag_id}/anwesend")
def auftrag_anwesend(auftrag_id: int, session: Session = Depends(hole_session),
                     werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                     nutzer: Nutzer = Depends(aktueller_nutzer)):
    """Die Auftragsseite meldet sich alle 15 Sekunden: "Ich habe ihn noch offen"."""
    auftrag = hole_auftrag_der_werkstatt(session, auftrag_id, werkstatt)
    auftrag_anwesenheit_melden(session, auftrag, nutzer)
    return {"andere": wer_hat_auftrag_offen(session, auftrag, nutzer)}


@router.post("/auftraege/{auftrag_id}/verlassen")
def auftrag_verlassen(auftrag_id: int, session: Session = Depends(hole_session),
                      werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                      nutzer: Nutzer = Depends(aktueller_nutzer)):
    auftrag = hole_auftrag_der_werkstatt(session, auftrag_id, werkstatt)
    for a in session.exec(select(AuftragAnwesenheit).where(
            AuftragAnwesenheit.auftrag_id == auftrag.id,
            AuftragAnwesenheit.nutzer_id == nutzer.id)).all():
        session.delete(a)
    session.commit()
    return {"ok": True}
