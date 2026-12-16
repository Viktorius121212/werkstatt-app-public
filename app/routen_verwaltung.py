"""
Verwaltungs-Seiten fuer den Meister (Baustein 5):

    /meister/auftraege/neu        neuen Auftrag anlegen (Kunde + Fahrzeug + Befund)
    /meister/auftraege/{id}/daten Kunde und Fahrzeug bearbeiten (Formular auf der Auftragsseite)
    /meister/preisliste           Preisliste ansehen, ergaenzen, aendern
    /meister/preisliste/import    Datei reinziehen (Excel, CSV, PDF, Scan) -> Vorschau -> Uebernehmen
    /meister/einstellungen        Stammdaten der Werkstatt (fuer Rechnung und Kundenseite)
"""

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from sqlmodel import Session, select

from app.anmeldung import (aktuelle_werkstatt, aktueller_nutzer, ist_chef, nur_chef,
                           nutzer_der_werkstatt)
from app.datenbank import hole_session
from app.kennzeichen import LAENDER, kennzeichen_schoen, land_pruefen  # noqa: F401
from app.preisliste_import import (ImportFehler, datei_lesen, einheit_normal,
                                   mit_preisliste_abgleichen, preis_in_cent)
from app.modelle import (Auftrag, Fahrzeug, Kunde, Nutzer, Positionsart, Preisposition,
                         Werkstatt)
from app.vorlagen import euro_zu_cent, templates

router = APIRouter(prefix="/meister", include_in_schema=False,
                   dependencies=[Depends(aktueller_nutzer)])


MAX_UPLOAD = 15 * 1024 * 1024


def leer_zu_none(text: Optional[str]) -> Optional[str]:
    """Leere Formularfelder als 'nichts' (None) speichern, nicht als ''."""
    text = (text or "").strip()
    return text or None


def km_aus_text(text: Optional[str]) -> Optional[int]:
    """'123.456' oder '123456' -> 123456, leer -> None"""
    text = (text or "").replace(".", "").replace(" ", "").strip()
    if not text:
        return None
    if not text.isdigit():
        raise HTTPException(400, "Kilometerstand bitte nur als Zahl eingeben")
    return int(text)


def cent_aus_text(text: str) -> int:
    try:
        return euro_zu_cent(text)
    except ValueError:
        raise HTTPException(400, f"'{text}' ist kein gültiger Betrag")


def datum_aus_text(text: Optional[str]) -> Optional[date]:
    """'2011-12-15' (Datumsfeld im Browser) oder '15.12.2011' -> Datum, leer -> None"""
    text = (text or "").strip()
    if not text:
        return None
    try:
        if "." in text:
            tag, monat, jahr = text.split(".")
            return date(int(jahr), int(monat), int(tag))
        return date.fromisoformat(text)
    except ValueError:
        raise HTTPException(400, "Erstzulassung bitte als Datum eingeben, z. B. 15.12.2011")


def kennzeichen_vergleich(text: str) -> str:
    """'ol-ab 123' und 'OL AB123' sollen als gleich gelten."""
    return text.upper().replace(" ", "").replace("-", "")


# --- Neuer Auftrag -------------------------------------------------------------

@router.get("/auftraege/neu")
def auftrag_neu_seite(request: Request, session: Session = Depends(hole_session),
                      werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                      nutzer: Nutzer = Depends(aktueller_nutzer)):
    return templates.TemplateResponse(request, "auftrag_neu.html", {
        "werkstatt": werkstatt, "alle_nutzer": nutzer_der_werkstatt(session, werkstatt.id),
        "ich": nutzer,
    })


def pruefe_zustaendig(session: Session, zustaendig_id: str, werkstatt: Werkstatt):
    """Formularwert ('' = niemand, sonst Nummer) pruefen.
    Nur Leute aus der EIGENEN Werkstatt duerfen zustaendig sein."""
    if not zustaendig_id.strip():
        return None
    if not zustaendig_id.strip().isdigit():
        raise HTTPException(400, "Unbekannter Mitarbeiter")
    nutzer = session.get(Nutzer, int(zustaendig_id))
    if nutzer is None or nutzer.werkstatt_id != werkstatt.id:
        raise HTTPException(400, "Unbekannter Mitarbeiter")
    return nutzer.id


@router.post("/auftraege/neu")
def auftrag_neu_speichern(
    kennzeichen: str = Form(...), land: str = Form("D"), marke: str = Form(""), modell: str = Form(""),
    fin: str = Form(""), km_stand: str = Form(""), erstzulassung: str = Form(""),
    kunde_name: str = Form(...), kunde_email: str = Form(""), kunde_telefon: str = Form(""),
    kunde_strasse: str = Form(""), kunde_plz: str = Form(""), kunde_ort: str = Form(""),
    befund: str = Form(""), zustaendig_id: str = Form(""),
    session: Session = Depends(hole_session),
    werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
    nutzer: Nutzer = Depends(aktueller_nutzer),
):
    """Kennt die Werkstatt das Kennzeichen schon, nehmen wir Fahrzeug und Kunde von damals."""
    fahrzeug = None
    for f in session.exec(select(Fahrzeug).where(Fahrzeug.werkstatt_id == werkstatt.id)).all():
        if kennzeichen_vergleich(f.kennzeichen) == kennzeichen_vergleich(kennzeichen):
            fahrzeug = f
            break

    if fahrzeug is None:
        kunde = Kunde(werkstatt_id=werkstatt.id, name=kunde_name.strip(),
                      email=leer_zu_none(kunde_email), telefon=leer_zu_none(kunde_telefon),
                      strasse=leer_zu_none(kunde_strasse), plz=leer_zu_none(kunde_plz),
                      ort=leer_zu_none(kunde_ort))
        session.add(kunde)
        session.commit()
        session.refresh(kunde)
        fahrzeug = Fahrzeug(werkstatt_id=werkstatt.id, kunde_id=kunde.id,
                            kennzeichen=kennzeichen_schoen(kennzeichen, land_pruefen(land)),
                            land=land_pruefen(land), marke=marke.strip(),
                            modell=modell.strip(), fin=leer_zu_none(fin),
                            km_stand=km_aus_text(km_stand),
                            erstzulassung=datum_aus_text(erstzulassung))
    else:
        km = km_aus_text(km_stand)
        if km is not None:
            fahrzeug.km_stand = km
    session.add(fahrzeug)
    session.commit()
    session.refresh(fahrzeug)

    # Ohne Auswahl ist zustaendig, wer den Auftrag anlegt
    zustaendig = pruefe_zustaendig(session, zustaendig_id, werkstatt) or nutzer.id
    auftrag = Auftrag(werkstatt_id=werkstatt.id, fahrzeug_id=fahrzeug.id, befund=befund.strip(),
                      zustaendig_id=zustaendig)
    session.add(auftrag)
    session.commit()
    session.refresh(auftrag)
    return RedirectResponse(f"/meister/auftraege/{auftrag.id}", status_code=303)


# --- Kunde und Fahrzeug bearbeiten -------------------------------------------------

@router.post("/auftraege/{auftrag_id}/daten")
def auftrag_daten_speichern(
    auftrag_id: int,
    kennzeichen: str = Form(...), land: str = Form("D"), marke: str = Form(""), modell: str = Form(""),
    fin: str = Form(""), km_stand: str = Form(""), erstzulassung: str = Form(""),
    kunde_name: str = Form(...), kunde_email: str = Form(""), kunde_telefon: str = Form(""),
    kunde_strasse: str = Form(""), kunde_plz: str = Form(""), kunde_ort: str = Form(""),
    session: Session = Depends(hole_session),
    werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
):
    auftrag = session.get(Auftrag, auftrag_id)
    if auftrag is None or auftrag.werkstatt_id != werkstatt.id:
        raise HTTPException(404, "Auftrag nicht gefunden")
    fahrzeug = session.get(Fahrzeug, auftrag.fahrzeug_id)
    kunde = session.get(Kunde, fahrzeug.kunde_id)

    fahrzeug.land = land_pruefen(land)
    fahrzeug.kennzeichen = kennzeichen_schoen(kennzeichen, fahrzeug.land)
    fahrzeug.marke = marke.strip()
    fahrzeug.modell = modell.strip()
    fahrzeug.fin = leer_zu_none(fin)
    fahrzeug.km_stand = km_aus_text(km_stand)
    fahrzeug.erstzulassung = datum_aus_text(erstzulassung)
    kunde.name = kunde_name.strip()
    kunde.email = leer_zu_none(kunde_email)
    kunde.telefon = leer_zu_none(kunde_telefon)
    kunde.strasse = leer_zu_none(kunde_strasse)
    kunde.plz = leer_zu_none(kunde_plz)
    kunde.ort = leer_zu_none(kunde_ort)
    session.add_all([fahrzeug, kunde])
    session.commit()
    return RedirectResponse(f"/meister/auftraege/{auftrag_id}?gespeichert=1", status_code=303)


@router.post("/auftraege/{auftrag_id}/zustaendig")
def zustaendig_aendern(auftrag_id: int, zustaendig_id: str = Form(""),
                       session: Session = Depends(hole_session),
                       werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
    auftrag = session.get(Auftrag, auftrag_id)
    if auftrag is None or auftrag.werkstatt_id != werkstatt.id:
        raise HTTPException(404, "Auftrag nicht gefunden")
    auftrag.zustaendig_id = pruefe_zustaendig(session, zustaendig_id, werkstatt)
    session.add(auftrag)
    session.commit()
    return RedirectResponse(f"/meister/auftraege/{auftrag_id}?gespeichert=1", status_code=303)


# --- Preisliste ------------------------------------------------------------------
# Ansehen duerfen alle, aendern nur der Chef (nur_chef).

def hole_preis_oder_404(session: Session, preis_id: int, werkstatt: Werkstatt) -> Preisposition:
    preis = session.get(Preisposition, preis_id)
    if preis is None or preis.werkstatt_id != werkstatt.id:
        raise HTTPException(404, "Preis nicht gefunden")
    return preis


def aktive_preise(session: Session, werkstatt: Werkstatt) -> list[Preisposition]:
    return session.exec(
        select(Preisposition)
        .where(Preisposition.werkstatt_id == werkstatt.id, Preisposition.aktiv == True)  # noqa: E712
        .order_by(Preisposition.bezeichnung)
    ).all()


@router.get("/preisliste")
def preisliste_seite(request: Request, neu: int = 0, geaendert: int = 0,
                     session: Session = Depends(hole_session),
                     werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                     nutzer: Nutzer = Depends(aktueller_nutzer)):
    return templates.TemplateResponse(request, "preisliste.html", {
        "preise": aktive_preise(session, werkstatt), "werkstatt": werkstatt,
        "darf_aendern": ist_chef(nutzer), "neu": neu, "geaendert": geaendert})


# --- Preisliste importieren: Datei -> Vorschau -> Uebernehmen (nur Chef) --------------

@router.get("/preisliste/import")
def import_seite(request: Request, werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                 chef: Nutzer = Depends(nur_chef)):
    return templates.TemplateResponse(request, "preisliste_import.html", {"zeilen": [], "fehler": ""})


@router.post("/preisliste/import")
def import_datei(request: Request, datei: UploadFile = File(...),
                 session: Session = Depends(hole_session),
                 werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                 chef: Nutzer = Depends(nur_chef)):
    """Datei lesen und die erkannten Zeilen als Vorschau zeigen. Gespeichert wird noch nichts."""
    try:
        ergebnis = datei_lesen(datei.filename or "", datei.file.read(MAX_UPLOAD + 1))
    except ImportFehler as fehler:
        return templates.TemplateResponse(request, "preisliste_import.html",
                                          {"zeilen": [], "fehler": str(fehler)})
    mit_preisliste_abgleichen(ergebnis.zeilen, aktive_preise(session, werkstatt))
    return templates.TemplateResponse(request, "preisliste_import.html", {
        "zeilen": ergebnis.zeilen, "quelle": ergebnis.quelle, "hinweis": ergebnis.hinweis,
        "dateiname": datei.filename, "fehler": ""})


@router.post("/preisliste/import/uebernehmen")
def import_uebernehmen(nehmen: list[int] = Form([]), bezeichnung: list[str] = Form([]),
                       artikelnummer: list[str] = Form([]), preis: list[str] = Form([]),
                       einheit: list[str] = Form([]), art: list[str] = Form([]),
                       vorhanden_id: list[str] = Form([]),
                       session: Session = Depends(hole_session),
                       werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                       chef: Nutzer = Depends(nur_chef)):
    """Die angehakten Zeilen aus der Vorschau speichern: neue Eintraege anlegen,
    vorhandene (gleiche Artikelnummer/Bezeichnung) bekommen den neuen Preis."""
    neu = geaendert = 0
    for i in sorted(set(nehmen)):
        if i >= len(bezeichnung) or not bezeichnung[i].strip():
            continue
        cent = preis_in_cent(preis[i]) if i < len(preis) else None
        if cent is None:
            continue
        alt_id = int(vorhanden_id[i]) if i < len(vorhanden_id) and vorhanden_id[i].isdigit() else None
        alt = session.get(Preisposition, alt_id) if alt_id else None
        if alt is not None and alt.werkstatt_id == werkstatt.id:
            alt.preis_cent = cent
            alt.bezeichnung = bezeichnung[i].strip()
            alt.artikelnummer = leer_zu_none(artikelnummer[i]) or alt.artikelnummer
            alt.einheit = einheit_normal(einheit[i]) if i < len(einheit) else alt.einheit
            alt.aktiv = True
            session.add(alt)
            geaendert += 1
        else:
            session.add(Preisposition(
                werkstatt_id=werkstatt.id, bezeichnung=bezeichnung[i].strip()[:200], preis_cent=cent,
                artikelnummer=leer_zu_none(artikelnummer[i] if i < len(artikelnummer) else ""),
                einheit=einheit_normal(einheit[i] if i < len(einheit) else "Stück"),
                art=Positionsart.ARBEIT if i < len(art) and art[i] == "arbeit" else Positionsart.TEIL))
            neu += 1
    session.commit()
    return RedirectResponse(f"/meister/preisliste?neu={neu}&geaendert={geaendert}", status_code=303)


@router.post("/preisliste")
def preis_neu(bezeichnung: str = Form(...), preis: str = Form(...),
              einheit: str = Form("Stück"), art: Positionsart = Form(Positionsart.TEIL),
              artikelnummer: str = Form(""),
              session: Session = Depends(hole_session),
              werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
              chef: Nutzer = Depends(nur_chef)):
    session.add(Preisposition(werkstatt_id=werkstatt.id, bezeichnung=bezeichnung.strip(),
                              preis_cent=cent_aus_text(preis), einheit=einheit.strip() or "Stück",
                              art=art, artikelnummer=leer_zu_none(artikelnummer)))
    session.commit()
    return RedirectResponse("/meister/preisliste", status_code=303)


@router.post("/preisliste/{preis_id}")
def preis_aendern(preis_id: int, bezeichnung: str = Form(...), preis: str = Form(...),
                  einheit: str = Form("Stück"), artikelnummer: str = Form(""),
                  session: Session = Depends(hole_session),
                  werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                  chef: Nutzer = Depends(nur_chef)):
    eintrag = hole_preis_oder_404(session, preis_id, werkstatt)
    eintrag.bezeichnung = bezeichnung.strip()
    eintrag.preis_cent = cent_aus_text(preis)
    eintrag.einheit = einheit.strip() or "Stück"
    eintrag.artikelnummer = leer_zu_none(artikelnummer)
    session.add(eintrag)
    session.commit()
    return RedirectResponse("/meister/preisliste", status_code=303)


@router.post("/preisliste/{preis_id}/entfernen")
def preis_entfernen(preis_id: int, session: Session = Depends(hole_session),
                    werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                    chef: Nutzer = Depends(nur_chef)):
    """Nicht wirklich loeschen, nur ausblenden (alte KVAs verweisen evtl. darauf)."""
    eintrag = hole_preis_oder_404(session, preis_id, werkstatt)
    eintrag.aktiv = False
    session.add(eintrag)
    session.commit()
    return RedirectResponse("/meister/preisliste", status_code=303)


# --- Einstellungen (Stammdaten der Werkstatt) ----------------------------------------

AUSSEHEN = {"werkhalle": "Hell (Werkhalle)", "carbon": "Dunkel (Carbon)",
            "auto": "Automatisch wie das Handy"}


@router.get("/einstellungen")
def einstellungen_seite(request: Request, gespeichert: bool = False,
                        session: Session = Depends(hole_session),
                        werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                        nutzer: Nutzer = Depends(aktueller_nutzer)):
    return templates.TemplateResponse(request, "einstellungen.html", {
        "werkstatt": werkstatt, "gespeichert": gespeichert, "darf_aendern": ist_chef(nutzer),
        "ich": nutzer, "aussehen_auswahl": AUSSEHEN,
        "team": nutzer_der_werkstatt(session, werkstatt.id)})


@router.post("/team/{nutzer_id}/rechte")
def team_rechte(nutzer_id: int, darf_rechnungen: bool = Form(False),
                session: Session = Depends(hole_session),
                werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                chef: Nutzer = Depends(nur_chef)):
    """Chef schaltet fuer einen Mitarbeiter ein, dass er Rechnungen erstellen darf."""
    mitarbeiter = session.get(Nutzer, nutzer_id)
    if mitarbeiter is None or mitarbeiter.werkstatt_id != werkstatt.id or mitarbeiter.betreiber:
        raise HTTPException(404, "Nutzer nicht gefunden")
    mitarbeiter.darf_rechnungen = darf_rechnungen
    session.add(mitarbeiter)
    session.commit()
    return RedirectResponse("/meister/einstellungen?gespeichert=true#team", status_code=303)


@router.post("/aussehen")
def aussehen_speichern(aussehen: str = Form(...), session: Session = Depends(hole_session),
                       nutzer: Nutzer = Depends(aktueller_nutzer)):
    """Hell, Dunkel oder automatisch - darf jeder fuer sich selbst einstellen."""
    if aussehen not in AUSSEHEN:
        raise HTTPException(400, "Unbekanntes Aussehen")
    nutzer.aussehen = aussehen
    session.add(nutzer)
    session.commit()
    return RedirectResponse("/meister/einstellungen?gespeichert=true", status_code=303)


@router.post("/einstellungen")
def einstellungen_speichern(
    name: str = Form(...), email: str = Form(...), inhaber: str = Form(""),
    strasse: str = Form(""), plz: str = Form(""), ort: str = Form(""), telefon: str = Form(""),
    steuernummer: str = Form(""), ust_id: str = Form(""),
    iban: str = Form(""), bic: str = Form(""), bank: str = Form(""),
    stundensatz: str = Form(...), zahlungsziel_tage: int = Form(14),
    aw_preis: str = Form(""), aw_pro_stunde: int = Form(12), arbeitseinheit: str = Form("Std"),
    kva_gueltig_tage: int = Form(14), kva_hinweis: str = Form(""), agb_hinweis: str = Form(""),
    rechnung_hinweis: str = Form(""),
    session: Session = Depends(hole_session),
    werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
    chef: Nutzer = Depends(nur_chef),
):
    werkstatt.name = name.strip()
    werkstatt.email = email.strip()
    werkstatt.inhaber = leer_zu_none(inhaber)
    werkstatt.strasse = leer_zu_none(strasse)
    werkstatt.plz = leer_zu_none(plz)
    werkstatt.ort = leer_zu_none(ort)
    werkstatt.telefon = leer_zu_none(telefon)
    werkstatt.steuernummer = leer_zu_none(steuernummer)
    werkstatt.ust_id = leer_zu_none(ust_id)
    werkstatt.iban = leer_zu_none(iban)
    werkstatt.bic = leer_zu_none(bic)
    werkstatt.bank = leer_zu_none(bank)
    werkstatt.stundensatz_cent = cent_aus_text(stundensatz)
    werkstatt.zahlungsziel_tage = max(0, zahlungsziel_tage)
    # Arbeitswerte (AW)
    werkstatt.aw_preis_cent = cent_aus_text(aw_preis) if aw_preis.strip() else 0
    werkstatt.aw_pro_stunde = min(max(aw_pro_stunde, 1), 100)
    if arbeitseinheit == "AW" and werkstatt.aw_preis_cent <= 0:
        raise HTTPException(400, "Für Arbeitswerte bitte zuerst den Preis pro AW eintragen")
    werkstatt.arbeitseinheit = "AW" if arbeitseinheit == "AW" else "Std"
    # Standardtexte fuer KVA und Rechnung
    werkstatt.kva_gueltig_tage = max(0, kva_gueltig_tage)
    werkstatt.kva_hinweis = kva_hinweis.strip()
    werkstatt.agb_hinweis = agb_hinweis.strip()
    werkstatt.rechnung_hinweis = rechnung_hinweis.strip()
    session.add(werkstatt)
    session.commit()
    return RedirectResponse("/meister/einstellungen?gespeichert=true", status_code=303)
