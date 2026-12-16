"""
Baustein 5: Rechnung als PDF.

Bild dazu: Der Meister drueckt einen Stempel auf den angenommenen KVA.
Der Stempel bekommt die naechste freie Rechnungsnummer (1, 2, 3 ... ohne
Luecke), das PDF wird einmal gedruckt und abgeheftet (in der Datenbank).
Danach wird nichts mehr daran geaendert.

Pflichtangaben einer Rechnung (§ 14 Abs. 4 UStG), die hier draufstehen:
  - Name und Adresse der Werkstatt und des Kunden
  - Steuernummer ODER USt-IdNr. der Werkstatt
  - Rechnungsdatum und fortlaufende Rechnungsnummer
  - Menge und Art der Leistung (die Positionen)
  - Leistungsdatum
  - Netto, Steuersatz, Steuerbetrag, Brutto
"""

from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.kva import positionen_holen, summen_berechnen, zeilensumme_cent
from app.modelle import (Auftrag, Auftragsstatus, Fahrzeug, Kostenvoranschlag, Kunde,
                         KundenEntscheidung, Nutzer, Rechnung, Werkstatt)


class RechnungFehler(Exception):
    """Etwas fehlt oder passt nicht. Der Text wird dem Meister angezeigt."""


def heute() -> date:
    """Heutiges Datum in Deutschland (nicht UTC, sonst ist nachts 'gestern')."""
    return datetime.now(ZoneInfo("Europe/Berlin")).date()


def euro(cent: int) -> str:
    """123456 -> '1.234,56 €' (deutsche Schreibweise mit Tausenderpunkt)"""
    text = f"{cent / 100:,.2f}"                     # '1,234.56'
    text = text.replace(",", "X").replace(".", ",").replace("X", ".")
    return text + " €"


def x(text) -> str:
    """Text sicher fuer das PDF machen (Zeichen wie < und & wuerden sonst stoeren)."""
    return escape(str(text or ""))


def datum(tag: date) -> str:
    return tag.strftime("%d.%m.%Y")


def menge_text(menge: float) -> str:
    return str(int(menge)) if menge == int(menge) else f"{menge:g}".replace(".", ",")


def fehlende_angaben(werkstatt: Werkstatt, kunde: Kunde) -> list[str]:
    """Welche Pflichtangaben fehlen noch? Leere Liste = alles da."""
    fehlt = []
    for feld, name in [("strasse", "Straße"), ("plz", "PLZ"), ("ort", "Ort")]:
        if not getattr(werkstatt, feld):
            fehlt.append(f"Werkstatt: {name}")
    if not werkstatt.steuernummer and not werkstatt.ust_id:
        fehlt.append("Werkstatt: Steuernummer oder USt-IdNr.")
    for feld, name in [("strasse", "Straße"), ("plz", "PLZ"), ("ort", "Ort")]:
        if not getattr(kunde, feld):
            fehlt.append(f"Kunde: {name}")
    return fehlt


def rechnung_erstellen(session: Session, kva: Kostenvoranschlag,
                       leistungsdatum: date) -> Rechnung:
    """Erstellt die Rechnung zu einem angenommenen KVA (alles oder nichts)."""
    if kva.kunde_entscheidung != KundenEntscheidung.ANGENOMMEN:
        raise RechnungFehler("Der Kunde hat diesen KVA noch nicht angenommen.")
    schon_da = session.exec(select(Rechnung).where(Rechnung.kva_id == kva.id)).first()
    if schon_da:
        raise RechnungFehler(f"Für diesen KVA gibt es schon die Rechnung {schon_da.rechnungsnummer}.")

    werkstatt = session.get(Werkstatt, kva.werkstatt_id)
    auftrag = session.get(Auftrag, kva.auftrag_id)
    if auftrag.status == Auftragsstatus.STORNIERT:
        raise RechnungFehler("Der Auftrag ist storniert.")
    fahrzeug = session.get(Fahrzeug, auftrag.fahrzeug_id)
    kunde = session.get(Kunde, fahrzeug.kunde_id)

    fehlt = fehlende_angaben(werkstatt, kunde)
    if fehlt:
        raise RechnungFehler("Für die Rechnung fehlt noch: " + ", ".join(fehlt))

    positionen = positionen_holen(session, kva.id)
    summen = summen_berechnen(positionen, kva.mwst_prozent)
    nummer = naechste_nummer_ziehen(session, werkstatt.id)
    rechnung = Rechnung(
        werkstatt_id=werkstatt.id, auftrag_id=auftrag.id, kva_id=kva.id,
        nummer=nummer, rechnungsnummer=f"RE-{nummer:05d}",
        rechnungsdatum=heute(), leistungsdatum=leistungsdatum,
        kunde_name=kunde.name, mwst_prozent=kva.mwst_prozent, pdf=b"",
        **summen,
    )
    rechnung.pdf = rechnung_als_pdf(rechnung, werkstatt, kunde, fahrzeug, positionen,
                                    bedient_von_name(session, auftrag))

    auftrag.status = Auftragsstatus.ABGERECHNET
    session.add_all([rechnung, auftrag])
    try:
        session.commit()  # erst hier wird alles zusammen gespeichert -> keine Luecken
    except IntegrityError:
        # Zwei Klicks gleichzeitig auf denselben KVA: der zweite scheitert an "1 Rechnung pro KVA".
        # rollback nimmt auch das Hochzaehlen der Nummer zurueck -> keine Luecke.
        session.rollback()
        raise RechnungFehler("Für diesen KVA wurde gerade schon eine Rechnung erstellt.")
    session.refresh(rechnung)
    return rechnung


def naechste_nummer_ziehen(session: Session, werkstatt_id: int) -> int:
    """Zieht die naechste Rechnungsnummer - sicher, auch wenn zwei gleichzeitig klicken.

    Bild dazu: wie der Nummernautomat beim Amt. "Zaehler um 1 hoch und mir die Nummer
    geben" passiert in EINEM Schritt in der Datenbank (UPDATE ... RETURNING).
    Die Datenbank laesst dabei niemand anderen an diese Zeile, bis wir fertig sind
    (PostgreSQL sperrt die Zeile, SQLite die ganze Datei). Der Zweite wartet kurz
    und bekommt dann die naechste Nummer.
    Geht danach etwas schief, macht rollback auch das Hochzaehlen rueckgaengig.
    """
    neu = session.execute(
        update(Werkstatt).where(Werkstatt.id == werkstatt_id)
        .values(naechste_rechnungsnummer=Werkstatt.naechste_rechnungsnummer + 1)
        .returning(Werkstatt.naechste_rechnungsnummer)
        .execution_options(synchronize_session=False)
    ).scalar_one()
    return neu - 1


def rechnung_als_pdf(rechnung: Rechnung, werkstatt: Werkstatt, kunde: Kunde,
                     fahrzeug: Fahrzeug, positionen, bedient_von: str = "") -> bytes:
    """Baut das Rechnungs-PDF (A4) und gibt es als Bytes zurueck."""
    faellig = rechnung.rechnungsdatum + timedelta(days=werkstatt.zahlungsziel_tage)
    zahlung = (f"Bitte überweisen Sie den Gesamtbetrag von <b>{euro(rechnung.brutto_cent)}</b> "
               f"bis zum <b>{datum(faellig)}</b>")
    if werkstatt.iban:
        zahlung += f" auf das Konto IBAN {x(werkstatt.iban)}"
    zahlung += f" unter Angabe der Rechnungsnummer {rechnung.rechnungsnummer}."
    schluss = [zahlung]
    if werkstatt.rechnung_hinweis:
        schluss.append(x(werkstatt.rechnung_hinweis))
    return beleg_als_pdf(
        titel=f"Rechnung Nr. {rechnung.rechnungsnummer}",
        daten=[("Rechnungsdatum:", datum(rechnung.rechnungsdatum)),
               ("Leistungsdatum:", datum(rechnung.leistungsdatum))],
        werkstatt=werkstatt, kunde=kunde, fahrzeug=fahrzeug, positionen=positionen,
        summen={"netto_cent": rechnung.netto_cent, "mwst_cent": rechnung.mwst_cent,
                "brutto_cent": rechnung.brutto_cent},
        mwst_prozent=rechnung.mwst_prozent, schluss=schluss, bedient_von=bedient_von,
    )


def kva_als_pdf(kva: Kostenvoranschlag, werkstatt: Werkstatt, kunde: Kunde, fahrzeug: Fahrzeug,
                positionen, bedient_von: str = "") -> bytes:
    """Der Kostenvoranschlag als PDF - zum Ausdrucken oder fuer den Kunden."""
    erstellt = kva.erstellt_am if kva.erstellt_am.tzinfo else kva.erstellt_am.replace(tzinfo=timezone.utc)
    erstellt = erstellt.astimezone(ZoneInfo("Europe/Berlin")).date()
    daten = [("Datum:", datum(erstellt))]
    if werkstatt.kva_gueltig_tage:
        daten.append(("Gültig bis:", datum(erstellt + timedelta(days=werkstatt.kva_gueltig_tage))))
    schluss = []
    if werkstatt.kva_gueltig_tage:
        schluss.append(f"Dieser Kostenvoranschlag ist {werkstatt.kva_gueltig_tage} Tage "
                       "nach Erstellung gültig.")
    for text in [werkstatt.kva_hinweis, werkstatt.agb_hinweis]:
        if text:
            schluss.append(x(text))
    if kva.kunde_entscheidung is not None and kva.kunde_entschieden_am:
        # Freigabe-Nachweis direkt auf dem PDF (z. B. fuer die Kopie an den Kunden)
        am = kva.kunde_entschieden_am
        am = (am if am.tzinfo else am.replace(tzinfo=timezone.utc)).astimezone(ZoneInfo("Europe/Berlin"))
        wort = "Freigegeben" if kva.kunde_entscheidung.value == "angenommen" else "Abgelehnt"
        weg = "am Telefon" if kva.telefonisch else "online über den Kundenlink"
        daten.append((f"{wort}:", f"{am:%d.%m.%Y, %H:%M} Uhr ({weg})"))
    titel = f"Kostenvoranschlag Nr. KV-{kva.id:05d}"
    if kva.version > 1:
        titel += f" (Version {kva.version})"
    return beleg_als_pdf(titel=titel, daten=daten, werkstatt=werkstatt, kunde=kunde,
                         fahrzeug=fahrzeug, positionen=positionen,
                         summen=summen_berechnen(positionen, kva.mwst_prozent),
                         mwst_prozent=kva.mwst_prozent, schluss=schluss, bedient_von=bedient_von)


def beleg_als_pdf(titel: str, daten: list, werkstatt: Werkstatt, kunde: Kunde,
                  fahrzeug: Fahrzeug, positionen, summen: dict, mwst_prozent: int,
                  schluss: list[str], bedient_von: str = "") -> bytes:
    """Gemeinsamer Aufbau fuer Rechnung UND Kostenvoranschlag (A4).

    Kopf: links Kundenadresse (passt ins Fensterkuvert), rechts die Werkstatt.
    Dann Titel, Daten, Fahrzeug (Kennzeichen, FIN, Erstzulassung, km), die Positionen
    mit Artikelnummer, Summen, Schlusstexte und "Es bediente Sie".
    """
    puffer = BytesIO()
    dokument = SimpleDocTemplate(
        puffer, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
        topMargin=18 * mm, bottomMargin=30 * mm, title=titel, author=werkstatt.name,
    )
    stile = getSampleStyleSheet()
    normal = stile["Normal"]
    klein = normal.clone("klein", fontSize=8, leading=10)
    ueberschrift = stile["Heading1"]
    rechts = normal.clone("rechts", alignment=2)

    teile = []

    # --- Kopf: links Kunde, rechts Werkstatt ---------------------------------
    absender = x(" · ".join(t for t in [werkstatt.name, werkstatt.strasse,
                                         f"{werkstatt.plz or ''} {werkstatt.ort or ''}".strip()] if t))
    adresse = [x(kunde.name)]
    if kunde.strasse:
        adresse.append(x(kunde.strasse))
    if kunde.plz or kunde.ort:
        adresse.append(x(f"{kunde.plz or ''} {kunde.ort or ''}".strip()))
    kunde_block = f"<font size=7 color=grey>{absender}</font><br/><br/>" + "<br/>".join(adresse)
    werkstatt_zeilen = [f"<b>{x(werkstatt.name)}</b>"]
    if werkstatt.inhaber:
        werkstatt_zeilen.append(x(werkstatt.inhaber))
    if werkstatt.strasse:
        werkstatt_zeilen.append(x(werkstatt.strasse))
    if werkstatt.plz or werkstatt.ort:
        werkstatt_zeilen.append(x(f"{werkstatt.plz or ''} {werkstatt.ort or ''}".strip()))
    if werkstatt.telefon:
        werkstatt_zeilen.append(x(f"Tel. {werkstatt.telefon}"))
    werkstatt_zeilen.append(x(werkstatt.email))
    kopf = Table([[Paragraph(kunde_block, normal),
                   Paragraph("<br/>".join(werkstatt_zeilen), rechts)]],
                 colWidths=[95 * mm, 75 * mm])
    kopf.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    teile += [kopf, Spacer(1, 12 * mm)]

    # --- Titel, Daten und Fahrzeug ------------------------------------------------
    teile.append(Paragraph(x(titel), ueberschrift))
    zeilen = [[a, b] for a, b in daten]
    zeilen.append(["Kennzeichen:", x(f"{fahrzeug.kennzeichen} ({fahrzeug.land or 'D'})")])
    typ = f"{fahrzeug.marke} {fahrzeug.modell}".strip()
    if typ:
        zeilen.append(["Fahrzeug:", Paragraph(x(typ), normal)])
    if fahrzeug.fin:
        zeilen.append(["Fahrgestellnr.:", x(fahrzeug.fin)])
    if fahrzeug.erstzulassung:
        zeilen.append(["Erstzulassung:", datum(fahrzeug.erstzulassung)])
    if fahrzeug.km_stand is not None:
        zeilen.append(["km-Stand:", f"{fahrzeug.km_stand:,}".replace(",", ".")])
    angaben = Table(zeilen, colWidths=[35 * mm, 135 * mm])
    angaben.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                                 ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                                 ("TOPPADDING", (0, 0), (-1, -1), 1)]))
    teile += [angaben, Spacer(1, 8 * mm)]

    # --- Positionen -------------------------------------------------------------
    zeilen = [["Pos.", "Art.-Nr.", "Bezeichnung", "Menge", "Einzelpreis", "Gesamt"]]
    for nr, p in enumerate(positionen, start=1):
        zeilen.append([str(nr), Paragraph(x(p.artikelnummer or ""), klein),
                       Paragraph(x(p.bezeichnung), normal),
                       f"{menge_text(p.menge)} {p.einheit}",
                       euro(p.einzelpreis_cent), euro(zeilensumme_cent(p))])
    zeilen += [
        ["", "", "Summe netto", "", "", euro(summen["netto_cent"])],
        ["", "", f"zzgl. {mwst_prozent} % MwSt.", "", "", euro(summen["mwst_cent"])],
        ["", "", "Gesamtbetrag", "", "", euro(summen["brutto_cent"])],
    ]
    tabelle = Table(zeilen, colWidths=[10 * mm, 24 * mm, 62 * mm, 22 * mm, 25 * mm, 27 * mm],
                    repeatRows=1)
    letzte = len(zeilen) - 1
    tabelle.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8ecf1")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("ALIGN", (3, 0), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.grey),
        ("LINEABOVE", (0, letzte - 2), (-1, letzte - 2), 0.5, colors.grey),
        ("LINEABOVE", (0, letzte), (-1, letzte), 1, colors.black),
        ("FONTNAME", (0, letzte), (-1, letzte), "Helvetica-Bold"),
    ]))
    teile += [tabelle, Spacer(1, 8 * mm)]

    # --- Schlusstexte und "Es bediente Sie" -------------------------------------------
    for absatz in schluss:
        teile += [Paragraph(absatz, normal), Spacer(1, 2 * mm)]
    if bedient_von:
        teile += [Spacer(1, 4 * mm), Paragraph(f"Es bediente Sie: {x(bedient_von)}", normal)]

    # --- Fusszeile auf jeder Seite (Steuer- und Bankdaten) -------------------------
    fuss = [werkstatt.name]
    if werkstatt.steuernummer:
        fuss.append(f"Steuernr. {werkstatt.steuernummer}")
    if werkstatt.ust_id:
        fuss.append(f"USt-IdNr. {werkstatt.ust_id}")
    bank = " · ".join(t for t in [werkstatt.bank, werkstatt.iban and f"IBAN {werkstatt.iban}",
                                  werkstatt.bic and f"BIC {werkstatt.bic}"] if t)

    def fusszeile(leinwand, doc):
        leinwand.saveState()
        leinwand.setFont("Helvetica", 8)
        leinwand.setFillColor(colors.grey)
        leinwand.drawCentredString(A4[0] / 2, 18 * mm, " · ".join(fuss))
        if bank:
            leinwand.drawCentredString(A4[0] / 2, 14 * mm, bank)
        leinwand.drawRightString(A4[0] - 20 * mm, 10 * mm, f"Seite {doc.page}")
        leinwand.restoreState()

    dokument.build(teile, onFirstPage=fusszeile, onLaterPages=fusszeile)
    return puffer.getvalue()


def bedient_von_name(session: Session, auftrag: Auftrag) -> str:
    """Name des Zustaendigen fuer "Es bediente Sie: ..." (leer, wenn niemand)."""
    if not auftrag.zustaendig_id:
        return ""
    nutzer = session.get(Nutzer, auftrag.zustaendig_id)
    return (nutzer.name or "") if nutzer else ""


def kva_pdf_erzeugen(session: Session, kva: Kostenvoranschlag) -> bytes:
    """KVA-PDF mit allen Daten aus der Datenbank (fuer Ansicht, Download und E-Mail-Kopie)."""
    auftrag = session.get(Auftrag, kva.auftrag_id)
    fahrzeug = session.get(Fahrzeug, auftrag.fahrzeug_id)
    kunde = session.get(Kunde, fahrzeug.kunde_id)
    werkstatt = session.get(Werkstatt, kva.werkstatt_id)
    return kva_als_pdf(kva, werkstatt, kunde, fahrzeug, positionen_holen(session, kva.id),
                       bedient_von_name(session, auftrag))
