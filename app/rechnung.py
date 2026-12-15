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

from datetime import date, datetime, timedelta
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
                         KundenEntscheidung, Rechnung, Werkstatt)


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
    rechnung.pdf = rechnung_als_pdf(rechnung, werkstatt, kunde, fahrzeug, positionen)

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
                     fahrzeug: Fahrzeug, positionen) -> bytes:
    """Baut das PDF (A4) und gibt es als Bytes zurueck."""
    puffer = BytesIO()
    dokument = SimpleDocTemplate(
        puffer, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
        topMargin=18 * mm, bottomMargin=30 * mm,
        title=f"Rechnung {rechnung.rechnungsnummer}", author=werkstatt.name,
    )
    stile = getSampleStyleSheet()
    normal = stile["Normal"]
    klein = stile["Normal"].clone("klein", fontSize=8, leading=10, textColor=colors.grey)
    titel = stile["Heading1"]
    rechts = normal.clone("rechts", alignment=2)

    teile = []

    # --- Kopf: links Kunde, rechts Werkstatt ---------------------------------
    absender = x(f"{werkstatt.name} · {werkstatt.strasse} · {werkstatt.plz} {werkstatt.ort}")
    kunde_block = (f"<font size=7 color=grey>{absender}</font><br/><br/>"
                   f"{x(kunde.name)}<br/>{x(kunde.strasse)}<br/>{x(kunde.plz)} {x(kunde.ort)}")
    werkstatt_zeilen = [f"<b>{x(werkstatt.name)}</b>"]
    if werkstatt.inhaber:
        werkstatt_zeilen.append(x(werkstatt.inhaber))
    werkstatt_zeilen += [x(werkstatt.strasse), x(f"{werkstatt.plz} {werkstatt.ort}")]
    if werkstatt.telefon:
        werkstatt_zeilen.append(x(f"Tel. {werkstatt.telefon}"))
    werkstatt_zeilen.append(x(werkstatt.email))
    kopf = Table([[Paragraph(kunde_block, normal),
                   Paragraph("<br/>".join(werkstatt_zeilen), rechts)]],
                 colWidths=[95 * mm, 75 * mm])
    kopf.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    teile += [kopf, Spacer(1, 14 * mm)]

    # --- Titel und Daten ------------------------------------------------------
    teile.append(Paragraph(f"Rechnung Nr. {rechnung.rechnungsnummer}", titel))
    fahrzeug_text = f"{fahrzeug.kennzeichen} · {fahrzeug.marke} {fahrzeug.modell}"
    if fahrzeug.fin:
        fahrzeug_text += f" · FIN {fahrzeug.fin}"
    if fahrzeug.km_stand is not None:
        fahrzeug_text += f" · {fahrzeug.km_stand} km"
    angaben = Table([
        ["Rechnungsdatum:", datum(rechnung.rechnungsdatum)],
        ["Leistungsdatum:", datum(rechnung.leistungsdatum)],
        ["Fahrzeug:", Paragraph(x(fahrzeug_text), normal)],
    ], colWidths=[35 * mm, 135 * mm])
    angaben.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    teile += [angaben, Spacer(1, 8 * mm)]

    # --- Positionen -------------------------------------------------------------
    zeilen = [["Pos.", "Bezeichnung", "Menge", "Einzelpreis", "Gesamt"]]
    for nr, p in enumerate(positionen, start=1):
        zeilen.append([str(nr), Paragraph(x(p.bezeichnung), normal),
                       f"{menge_text(p.menge)} {p.einheit}",
                       euro(p.einzelpreis_cent), euro(zeilensumme_cent(p))])
    zeilen += [
        ["", "Summe netto", "", "", euro(rechnung.netto_cent)],
        ["", f"zzgl. {rechnung.mwst_prozent} % MwSt.", "", "", euro(rechnung.mwst_cent)],
        ["", "Gesamtbetrag", "", "", euro(rechnung.brutto_cent)],
    ]
    tabelle = Table(zeilen, colWidths=[12 * mm, 78 * mm, 25 * mm, 27 * mm, 28 * mm],
                    repeatRows=1)
    letzte = len(zeilen) - 1
    tabelle.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8ecf1")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.grey),
        ("LINEABOVE", (0, letzte - 2), (-1, letzte - 2), 0.5, colors.grey),
        ("LINEABOVE", (0, letzte), (-1, letzte), 1, colors.black),
        ("FONTNAME", (0, letzte), (-1, letzte), "Helvetica-Bold"),
    ]))
    teile += [tabelle, Spacer(1, 10 * mm)]

    # --- Zahlungshinweis --------------------------------------------------------
    faellig = rechnung.rechnungsdatum + timedelta(days=werkstatt.zahlungsziel_tage)
    zahlung = (f"Bitte überweisen Sie den Gesamtbetrag von <b>{euro(rechnung.brutto_cent)}</b> "
               f"bis zum <b>{datum(faellig)}</b>")
    if werkstatt.iban:
        zahlung += f" auf das Konto IBAN {x(werkstatt.iban)}"
    zahlung += f" unter Angabe der Rechnungsnummer {rechnung.rechnungsnummer}."
    teile += [Paragraph(zahlung, normal), Spacer(1, 4 * mm),
              Paragraph("Vielen Dank für Ihren Auftrag!", normal)]

    # --- Fusszeile auf jeder Seite (Steuer- und Bankdaten) -------------------------
    fuss = [werkstatt.name]
    if werkstatt.steuernummer:
        fuss.append(f"Steuernr. {werkstatt.steuernummer}")
    if werkstatt.ust_id:
        fuss.append(f"USt-IdNr. {werkstatt.ust_id}")
    bank = " · ".join(x for x in [werkstatt.bank, werkstatt.iban and f"IBAN {werkstatt.iban}",
                                  werkstatt.bic and f"BIC {werkstatt.bic}"] if x)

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
