"""
Die Meister-Oberflaeche: echte Webseiten statt JSON.

Bild dazu: routen_kva.py sind die Schalter im Hinterzimmer (nur Daten).
Diese Datei ist der Verkaufsraum vorne: Sie holt die Daten und steckt sie in
eine "Schablone" (Template, Ordner app/templates), heraus kommt eine fertige
HTML-Seite fuer den Browser. Die Schablonen-Sprache heisst Jinja2.

Seiten:
    /meister                       Auftragsliste
    /meister/auftraege/{id}        ein Auftrag: Befund eingeben, "KVA erstellen"
    /meister/kva/{id}              KVA-Tabelle zum Bearbeiten und Freigeben,
                                   danach Kundenlink, WhatsApp, E-Mail (Baustein 4)

Nur mit Login (Baustein 6). Jeder sieht nur die Daten SEINER Werkstatt.
"""

from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel
from sqlmodel import Session, select

from app import fehlerprotokoll, papierkorb
from app.anmeldung import (aktuelle_werkstatt, aktueller_nutzer, anzeigename, nur_chef,
                           nutzer_der_werkstatt)
from app.papierkorb import auftrag_loeschbar
from app.datenbank import hole_session
from app.email_versand import email_aktiv, email_senden
from app.ki import KI_AKTIV, hole_ki
from app.kundenlink import jetzt, kundenlink, nachricht_an_kunden, whatsapp_link
from app.kva import positionen_holen, summen_berechnen
from app.vorlagen import STATUS_TEXT, templates
from app.modelle import (Auftrag, Auftragsstatus, Fahrzeug,
                         Kostenvoranschlag, KundenEntscheidung, KVAStatus, Kunde, Nutzer,
                         Rechnung, Werkstatt)
from app.rechnung import heute, kva_pdf_erzeugen
from app.routen_kva import (BefundEingabe, hole_kva_oder_404, kva_aus_befund_erzeugen,
                            KVAGibtEsSchon, andere_bearbeiter, anwesenheit_melden,
                            kva_freigeben, offener_entwurf, wer_erstellt_gerade,
                            auftrag_anwesenheit_melden, wer_hat_auftrag_offen,
                            kva_ueberarbeiten_schalter, entwurf_loeschen, neu_mit_ki)
from app.routen_kunde import entscheidung_speichern
from app import protokoll
from app.routen_kva import freigeben_vorbereiten

# Alle Seiten hier nur mit Login (Baustein 6)
router = APIRouter(prefix="/meister", include_in_schema=False,
                   dependencies=[Depends(aktueller_nutzer)])

def hole_auftrag_oder_404(session: Session, auftrag_id: int, werkstatt: Werkstatt) -> Auftrag:
    """Auftrag holen, aber NUR aus der eigenen Werkstatt (sonst 404)."""
    auftrag = session.get(Auftrag, auftrag_id)
    if auftrag is None or auftrag.werkstatt_id != werkstatt.id:
        raise HTTPException(404, "Auftrag nicht gefunden")
    return auftrag


# --- Seite 1: Auftragsliste -------------------------------------------------

REITER = {
    # Reiter oben in der Auftragsliste: welche Status gehoeren wohin?
    "offen": [Auftragsstatus.OFFEN, Auftragsstatus.KVA_ERSTELLT, Auftragsstatus.GESENDET,
              Auftragsstatus.FREIGEGEBEN, Auftragsstatus.ABGELEHNT],
    "erledigt": [Auftragsstatus.ERLEDIGT, Auftragsstatus.ABGERECHNET],
    "storniert": [Auftragsstatus.STORNIERT],
}


@router.get("")
def auftragsliste(request: Request, nur: str = "alle", reiter: str = "offen", meldung: str = "",
                  id: Optional[int] = None, text: str = "",
                  session: Session = Depends(hole_session),
                  werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                  nutzer: Nutzer = Depends(aktueller_nutzer)):
    """Auftraege der Werkstatt, aufgeteilt in Reiter: Offen | Erledigt | Storniert | Papierkorb.
    Mit ?nur=meine nur die, fuer die ich zustaendig bin."""
    if reiter not in REITER and reiter != "papierkorb":
        reiter = "offen"
    papierkorb.aufraeumen(session, werkstatt.id)  # Aelter als 30 Tage -> endgueltig weg
    namen = {n.id: anzeigename(n) for n in nutzer_der_werkstatt(session, werkstatt.id)}

    abfrage = select(Auftrag).where(Auftrag.werkstatt_id == werkstatt.id,
                                    Auftrag.geloescht_am == None)  # noqa: E711
    if nur == "meine":
        abfrage = abfrage.where(Auftrag.zustaendig_id == nutzer.id)
    alle = session.exec(abfrage.order_by(Auftrag.id.desc())).all()
    korb = papierkorb.inhalt(session, werkstatt.id, namen)
    anzahl = {name: sum(1 for a in alle if a.status in status) for name, status in REITER.items()}
    anzahl["papierkorb"] = len(korb)

    # Auftraege, bei denen eine Kundenantwort noch nicht angeschaut wurde
    mit_neuer_antwort = set(session.exec(
        select(Kostenvoranschlag.auftrag_id).where(
            Kostenvoranschlag.werkstatt_id == werkstatt.id,
            Kostenvoranschlag.antwort_ungelesen == True)  # noqa: E712
    ).all())

    zeilen = []
    for auftrag in alle:
        if reiter == "papierkorb" or auftrag.status not in REITER[reiter]:
            continue
        fahrzeug = session.get(Fahrzeug, auftrag.fahrzeug_id)
        kunde = session.get(Kunde, fahrzeug.kunde_id)
        zeilen.append({
            "auftrag": auftrag,
            "fahrzeug": fahrzeug,
            "kunde": kunde,
            "status_text": STATUS_TEXT.get(auftrag.status.value, auftrag.status.value),
            "neue_antwort": auftrag.id in mit_neuer_antwort,
            "zustaendig": namen.get(auftrag.zustaendig_id, ""),
        })

    return templates.TemplateResponse(request, "auftragsliste.html", {
        "zeilen": zeilen, "nur": nur, "reiter": reiter, "anzahl": anzahl,
        "papierkorb": korb if reiter == "papierkorb" else [],
        "tage": papierkorb.AUFBEWAHRUNG_TAGE,
        "meldung": meldung, "geloescht_id": id, "fehlertext": text,
        "zustand": liste_zustand(session, werkstatt)})


# --- Seite 2: Ein Auftrag ---------------------------------------------------

@router.get("/auftraege/{auftrag_id}")
def auftrag_seite(auftrag_id: int, request: Request, gespeichert: bool = False,
                  fehler: str = "", meldung: str = "", kva: Optional[int] = None,
                  session: Session = Depends(hole_session),
                  werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                  nutzer: Nutzer = Depends(aktueller_nutzer)):
    auftrag = hole_auftrag_oder_404(session, auftrag_id, werkstatt)
    fahrzeug = session.get(Fahrzeug, auftrag.fahrzeug_id)
    kunde = session.get(Kunde, fahrzeug.kunde_id)
    # Alle KVAs zu diesem Auftrag, neuester zuerst
    kvas = session.exec(
        select(Kostenvoranschlag)
        .where(Kostenvoranschlag.auftrag_id == auftrag.id,
               Kostenvoranschlag.geloescht_am == None)  # noqa: E711  (Papierkorb nicht zeigen)
        .order_by(Kostenvoranschlag.id.desc())
    ).all()
    entwurf = offener_entwurf(session, auftrag.id)
    im_papierkorb = auftrag.geloescht_am is not None
    if not im_papierkorb:
        auftrag_anwesenheit_melden(session, auftrag, nutzer)
    offen_bei = wer_hat_auftrag_offen(session, auftrag, nutzer)
    return templates.TemplateResponse(request, "auftrag.html", {
        "auftrag": auftrag, "fahrzeug": fahrzeug, "kunde": kunde, "kvas": kvas,
        "gespeichert": gespeichert, "fehler": fehler, "meldung": meldung,
        # Erstellt gerade jemand einen KVA? Gibt es schon einen Entwurf?
        "erstellt_gerade": anzeigename(wer_erstellt_gerade(session, auftrag)),
        "entwurf": entwurf,
        # Wer hat den Entwurf GERADE offen? (nicht dasselbe wie "Zustaendig")
        "offen_bei": offen_bei,
        "alle_nutzer": nutzer_der_werkstatt(session, werkstatt.id),
        "rechnungen": session.exec(select(Rechnung).where(Rechnung.auftrag_id == auftrag.id)).all(),
        "status_text": STATUS_TEXT.get(auftrag.status.value, auftrag.status.value),
        "zustand": auftrag_zustand(session, auftrag),
        "loeschbar": auftrag_loeschbar(session, auftrag),
        "storniert": auftrag.status == Auftragsstatus.STORNIERT,
        "ki_aktiv": KI_AKTIV,
        # Papierkorb: ganzer Auftrag geloescht? / gerade geloeschter Entwurf (fuer "Rueckgaengig")
        "im_papierkorb": im_papierkorb,
        "papierkorb_bis": papierkorb.endet_am(auftrag.geloescht_am) if im_papierkorb else None,
        "geloeschter_kva": kva,
    })


@router.post("/auftraege/{auftrag_id}/kva")
def kva_erstellen_formular(auftrag_id: int, befund: str = Form(...),
                           session: Session = Depends(hole_session),
                           ki=Depends(hole_ki),
                           werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                           nutzer: Nutzer = Depends(aktueller_nutzer)):
    """Das Formular 'KVA erstellen' landet hier.

    Wir benutzen einfach den Schalter aus Baustein 2 und leiten danach
    zur KVA-Seite weiter (303 = "geh jetzt bitte zu dieser Seite").
    Gibt es schon einen Entwurf, geht es zu dem. Erstellt gerade jemand
    anders einen, zurueck zum Auftrag mit Hinweis.
    """
    hole_auftrag_oder_404(session, auftrag_id, werkstatt)
    try:
        kva = kva_aus_befund_erzeugen(auftrag_id, BefundEingabe(befund=befund), session, ki,
                                      werkstatt, nutzer)
    except KVAGibtEsSchon as schon:
        return RedirectResponse(f"/meister/kva/{schon.kva_id}?meldung=entwurf_vorhanden",
                                status_code=303)
    except HTTPException as fehler:
        if fehler.status_code != 409:
            raise
        # Jemand anders erstellt gerade einen: Die Auftragsseite zeigt das selbst an
        return RedirectResponse(f"/meister/auftraege/{auftrag_id}", status_code=303)
    return RedirectResponse(f"/meister/kva/{kva['id']}", status_code=303)


def qr_svg(link: str) -> str:
    """QR-Code fuer den Kundenlink als SVG (zum Abscannen mit der Handy-Kamera)."""
    import segno
    return segno.make(link, error="m").svg_inline(scale=5, border=2, dark="#111", light="#fff")


# --- Seite 3: KVA bearbeiten ------------------------------------------------

@router.get("/kva/{kva_id:int}")
def kva_seite(kva_id: int, request: Request, meldung: str = "", fehler: str = "", kopiert: bool = False,
              session: Session = Depends(hole_session),
              werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
              nutzer: Nutzer = Depends(aktueller_nutzer)):
    kva = hole_kva_oder_404(session, kva_id, werkstatt)
    # Meister schaut die Kundenantwort jetzt an -> nicht mehr "neu"
    if kva.antwort_ungelesen:
        kva.antwort_ungelesen = False
        session.add(kva)
        session.commit()
        session.refresh(kva)
    auftrag = session.get(Auftrag, kva.auftrag_id)
    fahrzeug = session.get(Fahrzeug, auftrag.fahrzeug_id)
    kunde = session.get(Kunde, fahrzeug.kunde_id)
    # Wer hat den KVA gerade noch offen? (Hinweis "Tom bearbeitet gerade")
    andere = []
    if kva.status == KVAStatus.ENTWURF:
        anwesenheit_melden(session, kva, nutzer)
        andere = andere_bearbeiter(session, kva, nutzer)
    # Vorige Version (mit der Nachricht des Kunden, warum er abgelehnt hat)
    vorgaenger = session.get(Kostenvoranschlag, kva.vorgaenger_id) if kva.vorgaenger_id else None
    positionen = positionen_holen(session, kva.id)
    summen = summen_berechnen(positionen, kva.mwst_prozent)

    # Baustein 4: Link, WhatsApp-Knopf, E-Mail (erst nach dem Freigeben)
    link = text = wa_link = qr_code = ""
    if kva.kunden_token:
        link = kundenlink(request, kva.kunden_token)
        text = nachricht_an_kunden(kunde.name, fahrzeug.kennzeichen, summen["brutto_cent"],
                                   link, werkstatt.name)
        wa_link = whatsapp_link(kunde.telefon, text)
        qr_code = qr_svg(link)

    return templates.TemplateResponse(request, "kva.html", {
        "kva": kva, "auftrag": auftrag, "fahrzeug": fahrzeug, "werkstatt": werkstatt,
        "kunde": kunde, "positionen": positionen, "summen": summen,
        "gesperrt": (kva.status != KVAStatus.ENTWURF or auftrag.status == Auftragsstatus.STORNIERT
                     or kva.geloescht_am is not None or auftrag.geloescht_am is not None),
        "im_papierkorb": kva.geloescht_am is not None or auftrag.geloescht_am is not None,
        "link": link, "whatsapp_link": wa_link, "qr_code": qr_code, "email_aktiv": email_aktiv(),
        "meldung": meldung, "fehler": fehler, "kopiert": kopiert,
        "rechnung": session.exec(select(Rechnung).where(Rechnung.kva_id == kva.id)).first(),
        "heute": heute().isoformat(),
        "vorgaenger": vorgaenger,
        "andere": andere,
        "ki_aktiv": KI_AKTIV,
        "ohne_preis": [p for p in positionen if p.preis_fehlt],
        "storniert": auftrag.status == Auftragsstatus.STORNIERT,
        "zustand": auftrag_zustand(session, auftrag),
        "verlauf": protokoll.verlauf(session, kva.id),
        "gesendet_von": anzeigename(session.get(Nutzer, kva.gesendet_von_id)) if kva.gesendet_von_id else "",
        "wege": protokoll.WEGE,
    })


@router.post("/kva/{kva_id}/ueberarbeiten")
def kva_ueberarbeiten_formular(kva_id: int, session: Session = Depends(hole_session),
                               werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
    neu = kva_ueberarbeiten_schalter(kva_id, session, werkstatt)  # Schalter aus routen_kva.py
    return RedirectResponse(f"/meister/kva/{neu['id']}", status_code=303)


@router.post("/kva/{kva_id}/freigeben")
def kva_freigeben_formular(kva_id: int, stand: Optional[int] = Form(None),
                           session: Session = Depends(hole_session),
                           werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                           nutzer: Nutzer = Depends(aktueller_nutzer)):
    """Ersatz, falls JavaScript aus ist: senden ohne Auswahl (Weg "Link")."""
    kva = hole_kva_oder_404(session, kva_id, werkstatt)
    try:
        freigeben_vorbereiten(session, kva, stand, nutzer)
    except HTTPException as fehler:
        if fehler.status_code != 409:
            raise
        return RedirectResponse(f"/meister/kva/{kva_id}?fehler={quote(fehler.detail)}",
                                status_code=303)
    gesendet_vermerken(session, kva, "link", nutzer)
    session.commit()
    return RedirectResponse(f"/meister/kva/{kva_id}", status_code=303)


def gesendet_vermerken(session: Session, kva: Kostenvoranschlag, weg: str, nutzer: Nutzer,
                       details: Optional[str] = None) -> None:
    """Merkt sich: wie, wann, von wem gesendet - am KVA und im Protokoll (ohne commit)."""
    kva.gesendet_am = jetzt()
    kva.gesendet_weg = weg
    kva.gesendet_von_id = nutzer.id
    session.add(kva)
    summen = summen_berechnen(positionen_holen(session, kva.id), kva.mwst_prozent)
    text = f"Version {kva.version}, {summen['brutto_cent'] / 100:.2f} € brutto".replace(".", ",")
    protokoll.eintragen(session, kva, f"An Kunden gesendet: {protokoll.WEGE.get(weg, weg)}",
                        anzeigename(nutzer), f"{text}. {details}" if details else text)


class SendenEingabe(BaseModel):
    weg: str                      # whatsapp | email | qr | link
    stand: Optional[int] = None   # Stand des Entwurfs auf dem Bildschirm
    an: Optional[str] = None      # E-Mail-Adresse (nur bei weg=email)


@router.post("/kva/{kva_id}/senden")
def kva_senden(kva_id: int, eingabe: SendenEingabe, request: Request,
               session: Session = Depends(hole_session),
               werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
               nutzer: Nutzer = Depends(aktueller_nutzer)):
    """"An Kunden senden" mit Auswahl: E-Mail, WhatsApp, QR-Code oder Link kopieren.

    Ist der KVA noch Entwurf, wird er jetzt freigegeben (gesperrt, Kundenlink entsteht).
    Wurde er schon gesendet und der Kunde hat noch nicht geantwortet, kann man ihn
    auf einem anderen Weg noch einmal schicken. Antwort: Link und WhatsApp-Adresse
    (das Oeffnen von WhatsApp / Kopieren macht der Browser).
    """
    if eingabe.weg not in protokoll.WEGE:
        raise HTTPException(400, "Unbekannter Weg")
    kva = hole_kva_oder_404(session, kva_id, werkstatt)
    if kva.status == KVAStatus.ENTWURF:
        freigeben_vorbereiten(session, kva, eingabe.stand, nutzer)
        session.flush()
    elif kva.ersetzt_durch_id or kva.kunde_entscheidung is not None:
        raise HTTPException(409, "Der Kunde hat schon geantwortet (oder es gibt eine neuere Version).")
    auftrag = session.get(Auftrag, kva.auftrag_id)
    if auftrag.status == Auftragsstatus.STORNIERT:
        raise HTTPException(409, "Der Auftrag ist storniert.")
    fahrzeug = session.get(Fahrzeug, auftrag.fahrzeug_id)
    kunde = session.get(Kunde, fahrzeug.kunde_id)
    summen = summen_berechnen(positionen_holen(session, kva.id), kva.mwst_prozent)
    link = kundenlink(request, kva.kunden_token)
    text = nachricht_an_kunden(kunde.name, fahrzeug.kennzeichen, summen["brutto_cent"],
                               link, werkstatt.name)
    details = None
    if eingabe.weg == "email":
        an = (eingabe.an or kunde.email or "").strip()
        if not email_aktiv():
            session.rollback()
            raise HTTPException(409, "E-Mail-Versand ist noch nicht eingerichtet.")
        if "@" not in an:
            session.rollback()
            raise HTTPException(409, "Bitte eine E-Mail-Adresse des Kunden eintragen.")
        try:
            email_senden(an, f"Ihr Kostenvoranschlag für {fahrzeug.kennzeichen}",
                         text, werkstatt.name, werkstatt.email)
        except Exception as fehler:
            session.rollback()  # nichts gesendet -> bleibt, wie es war
            fehlerprotokoll.melden(session, "E-Mail an Kunden", repr(fehler), werkstatt_id=werkstatt.id)
            raise HTTPException(409, "Die E-Mail konnte gerade nicht verschickt werden. "
                                     "Bitte WhatsApp, QR-Code oder Link nehmen.")
        if not kunde.email:
            kunde.email = an
            session.add(kunde)
        kva.email_gesendet_am = jetzt()
        details = f"an {an}"
    gesendet_vermerken(session, kva, eingabe.weg, nutzer, details)
    session.commit()
    return {"ok": True, "link": link, "whatsapp": whatsapp_link(kunde.telefon, text),
            "ziel": f"/meister/kva/{kva.id}?meldung=gesendet_{eingabe.weg}"}


@router.post("/kva/{kva_id}/email")
def kva_per_email(kva_id: int, request: Request, an: str = Form(...),
                  session: Session = Depends(hole_session),
                  werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
    """Schickt dem Kunden den Link per E-Mail (nur wenn SMTP eingerichtet ist)."""
    kva = hole_kva_oder_404(session, kva_id, werkstatt)
    if not kva.kunden_token or kva.ersetzt_durch_id:
        raise HTTPException(409, "Erst freigeben, dann senden (und nur die neueste Version)")
    auftrag = session.get(Auftrag, kva.auftrag_id)
    fahrzeug = session.get(Fahrzeug, auftrag.fahrzeug_id)
    kunde = session.get(Kunde, fahrzeug.kunde_id)
    werkstatt = session.get(Werkstatt, kva.werkstatt_id)
    summen = summen_berechnen(positionen_holen(session, kva.id), kva.mwst_prozent)
    text = nachricht_an_kunden(kunde.name, fahrzeug.kennzeichen, summen["brutto_cent"],
                               kundenlink(request, kva.kunden_token), werkstatt.name)
    try:
        email_senden(an.strip(), f"Ihr Kostenvoranschlag für {fahrzeug.kennzeichen}",
                     text, werkstatt.name, werkstatt.email)
    except Exception as fehler:
        fehlerprotokoll.melden(session, "E-Mail an Kunden", repr(fehler),
                               werkstatt_id=werkstatt.id)
        return RedirectResponse(f"/meister/kva/{kva_id}?meldung=email_fehler", status_code=303)

    # Adresse beim Kunden merken, falls sie neu war
    if not kunde.email:
        kunde.email = an.strip()
        session.add(kunde)
    kva.email_gesendet_am = jetzt()
    session.add(kva)
    protokoll.eintragen(session, kva, "An Kunden gesendet: E-Mail", None, f"an {an.strip()}")
    session.commit()
    return RedirectResponse(f"/meister/kva/{kva_id}?meldung=email_ok", status_code=303)


@router.post("/kva/{kva_id}/telefonisch")
def kva_telefonisch(kva_id: int, entscheidung: KundenEntscheidung = Form(...),
                    session: Session = Depends(hole_session),
                    werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                    nutzer: Nutzer = Depends(aktueller_nutzer)):
    """Kunde hat am Telefon zu- oder abgesagt: Meister traegt es ein."""
    kva = hole_kva_oder_404(session, kva_id, werkstatt)
    if kva.status != KVAStatus.FREIGEGEBEN:
        raise HTTPException(409, "Erst freigeben")
    entscheidung_speichern(session, kva, entscheidung, telefonisch=True,
                           wer=anzeigename(nutzer))
    return RedirectResponse(f"/meister/kva/{kva_id}", status_code=303)


# --- Live-Aktualisierung: Hat sich etwas geaendert? ---------------------------------
# Die Seiten fragen alle paar Sekunden nach einem "Fingerabdruck" des Zustands.
# Ist er anders als beim Laden, laedt die Seite sich neu (F5 nicht mehr noetig).

def auftrag_zustand(session: Session, auftrag: Auftrag) -> str:
    session.refresh(auftrag)
    kvas = session.exec(select(Kostenvoranschlag).where(
        Kostenvoranschlag.auftrag_id == auftrag.id).order_by(Kostenvoranschlag.id)).all()
    teile = [auftrag.status.value, str(auftrag.zustaendig_id or ""), str(auftrag.geloescht_am is not None),
             anzeigename(wer_erstellt_gerade(session, auftrag))]
    for k in kvas:
        teile.append(f"{k.id}:{k.status.value}:{k.kunde_entscheidung and k.kunde_entscheidung.value}"
                     f":{k.ersetzt_durch_id}:{k.antwort_ungelesen}:{k.geloescht_am is not None}"
                     f":{k.gesendet_weg}:{k.kunde_geoeffnet_am is not None}")
    rechnungen = session.exec(select(Rechnung.id).where(Rechnung.auftrag_id == auftrag.id)).all()
    teile.append(f"R{len(rechnungen)}")
    return "|".join(teile)


def liste_zustand(session: Session, werkstatt: Werkstatt) -> str:
    teile = []
    for a in session.exec(select(Auftrag).where(Auftrag.werkstatt_id == werkstatt.id)
                          .order_by(Auftrag.id)).all():
        teile.append(f"{a.id}:{a.status.value}:{a.zustaendig_id}:{a.geloescht_am is not None}")
    neu = session.exec(select(Kostenvoranschlag.id).where(
        Kostenvoranschlag.werkstatt_id == werkstatt.id,
        Kostenvoranschlag.antwort_ungelesen == True)).all()  # noqa: E712
    teile.append("neu:" + ",".join(map(str, neu)))
    return "|".join(teile)


@router.get("/zustand")
def zustand_liste(session: Session = Depends(hole_session),
                  werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
    return {"zustand": liste_zustand(session, werkstatt)}


@router.get("/auftraege/{auftrag_id}/zustand")
def zustand_auftrag(auftrag_id: int, session: Session = Depends(hole_session),
                    werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
    return {"zustand": auftrag_zustand(session, hole_auftrag_oder_404(session, auftrag_id, werkstatt))}


# --- KVA als PDF, Entwurf loeschen, nochmal mit KI ------------------------------------

def kva_pdf_antwort(session: Session, kva: Kostenvoranschlag, herunterladen: bool) -> Response:
    pdf = kva_pdf_erzeugen(session, kva)
    art = "attachment" if herunterladen else "inline"
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'{art}; filename="Kostenvoranschlag_KV-{kva.id:05d}.pdf"'})


@router.get("/kva/{kva_id}.pdf")
def kva_pdf(kva_id: int, herunterladen: bool = False, session: Session = Depends(hole_session),
            werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
    return kva_pdf_antwort(session, hole_kva_oder_404(session, kva_id, werkstatt), herunterladen)


@router.post("/kva/{kva_id}/loeschen")
def kva_loeschen_formular(kva_id: int, session: Session = Depends(hole_session),
                          werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                          nutzer: Nutzer = Depends(aktueller_nutzer)):
    """Entwurf in den Papierkorb (30 Tage wiederherstellbar)."""
    kva = hole_kva_oder_404(session, kva_id, werkstatt)
    if kva.status != KVAStatus.ENTWURF:
        return RedirectResponse(f"/meister/kva/{kva_id}?fehler=" + quote(
            "Gesendete Kostenvoranschläge können nicht gelöscht werden."), status_code=303)
    if kva.geloescht_am is not None:
        return RedirectResponse(f"/meister/kva/{kva_id}", status_code=303)
    auftrag_id = entwurf_loeschen(session, kva, nutzer)
    return RedirectResponse(f"/meister/auftraege/{auftrag_id}?meldung=kva_geloescht&kva={kva_id}",
                            status_code=303)


@router.post("/kva/{kva_id}/wiederherstellen")
def kva_wiederherstellen(kva_id: int, session: Session = Depends(hole_session),
                         werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
    kva = hole_kva_oder_404(session, kva_id, werkstatt)
    if kva.geloescht_am is None:
        return RedirectResponse(f"/meister/kva/{kva_id}", status_code=303)
    try:
        papierkorb.entwurf_wiederherstellen(session, kva)
    except HTTPException as fehler:
        if fehler.status_code != 409:
            raise
        return RedirectResponse(f"/meister?reiter=papierkorb&meldung=fehler&text={quote(fehler.detail)}",
                                status_code=303)
    return RedirectResponse(f"/meister/kva/{kva_id}?meldung=wiederhergestellt", status_code=303)


@router.post("/kva/{kva_id}/endgueltig-loeschen")
def kva_endgueltig_loeschen(kva_id: int, session: Session = Depends(hole_session),
                            werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                            chef: Nutzer = Depends(nur_chef)):
    kva = hole_kva_oder_404(session, kva_id, werkstatt)
    papierkorb.entwurf_endgueltig_loeschen(session, kva)
    return RedirectResponse("/meister?reiter=papierkorb&meldung=endgueltig", status_code=303)


@router.post("/kva/{kva_id}/neu-mit-ki")
def kva_neu_mit_ki(kva_id: int, session: Session = Depends(hole_session), ki=Depends(hole_ki),
                   werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                   nutzer: Nutzer = Depends(aktueller_nutzer)):
    kva = hole_kva_oder_404(session, kva_id, werkstatt)
    try:
        geklappt = neu_mit_ki(session, kva, ki, nutzer)
    except HTTPException as fehler:
        if fehler.status_code != 409:
            raise
        return RedirectResponse(f"/meister/kva/{kva_id}?fehler={quote(fehler.detail)}",
                                status_code=303)
    meldung = "ki_ok" if geklappt else "ki_wieder_nicht"
    return RedirectResponse(f"/meister/kva/{kva_id}?meldung={meldung}", status_code=303)


# --- Auftrag loeschen (Papierkorb) oder stornieren ------------------------------------

@router.post("/auftraege/{auftrag_id}/loeschen")
def auftrag_loeschen(auftrag_id: int, session: Session = Depends(hole_session),
                     werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                     nutzer: Nutzer = Depends(aktueller_nutzer)):
    """Auftrag in den Papierkorb (30 Tage wiederherstellbar)."""
    auftrag = hole_auftrag_oder_404(session, auftrag_id, werkstatt)
    if not auftrag_loeschbar(session, auftrag):
        return RedirectResponse(f"/meister/auftraege/{auftrag_id}?fehler=" + quote(
            "Dieser Auftrag kann nicht mehr gelöscht werden (der Kunde hat schon einen "
            "Kostenvoranschlag bekommen). Bitte stattdessen stornieren."), status_code=303)
    papierkorb.auftrag_in_papierkorb(session, auftrag, nutzer)
    return RedirectResponse(f"/meister?meldung=auftrag_geloescht&id={auftrag_id}", status_code=303)


@router.post("/auftraege/{auftrag_id}/wiederherstellen")
def auftrag_wiederherstellen(auftrag_id: int, session: Session = Depends(hole_session),
                             werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
    auftrag = hole_auftrag_oder_404(session, auftrag_id, werkstatt)
    papierkorb.auftrag_wiederherstellen(session, auftrag)
    return RedirectResponse(f"/meister/auftraege/{auftrag_id}?meldung=wiederhergestellt",
                            status_code=303)


@router.post("/auftraege/{auftrag_id}/endgueltig-loeschen")
def auftrag_endgueltig_loeschen(auftrag_id: int, session: Session = Depends(hole_session),
                                werkstatt: Werkstatt = Depends(aktuelle_werkstatt),
                                chef: Nutzer = Depends(nur_chef)):
    auftrag = hole_auftrag_oder_404(session, auftrag_id, werkstatt)
    if auftrag.geloescht_am is None:
        raise HTTPException(409, "Nur Aufträge aus dem Papierkorb können endgültig gelöscht werden.")
    papierkorb.auftrag_endgueltig_loeschen(session, auftrag)
    return RedirectResponse("/meister?reiter=papierkorb&meldung=endgueltig", status_code=303)


@router.post("/auftraege/{auftrag_id}/stornieren")
def auftrag_stornieren(auftrag_id: int, session: Session = Depends(hole_session),
                       werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
    """Auftrag abbrechen. Bleibt zur Nachverfolgung sichtbar, der Kundenlink zeigt "storniert"."""
    auftrag = hole_auftrag_oder_404(session, auftrag_id, werkstatt)
    if auftrag.geloescht_am is not None:
        return RedirectResponse(f"/meister/auftraege/{auftrag_id}", status_code=303)
    if session.exec(select(Rechnung.id).where(Rechnung.auftrag_id == auftrag.id)).first():
        return RedirectResponse(f"/meister/auftraege/{auftrag_id}?fehler=" + quote(
            "Es gibt schon eine Rechnung. Ein abgerechneter Auftrag kann nicht storniert werden."),
            status_code=303)
    auftrag.status = Auftragsstatus.STORNIERT
    session.add(auftrag)
    session.commit()
    return RedirectResponse(f"/meister/auftraege/{auftrag_id}", status_code=303)
