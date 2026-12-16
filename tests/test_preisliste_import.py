"""Tests fuer den Preisliste-Import: Excel, CSV, PDF, Scan (Texterkennung), Vorschau, Uebernehmen."""

import io

from openpyxl import Workbook
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from sqlmodel import select

from app import preisliste_import as pi
from app.modelle import Positionsart, Preisposition
from tests.test_demo_punkte import als_mitarbeiter


def pdf_mit_zeilen(zeilen: list[str]) -> bytes:
    """Kleiner KVA als PDF, so wie ihn ein Werkstattprogramm druckt."""
    puffer = io.BytesIO()
    blatt = canvas.Canvas(puffer, pagesize=A4)
    y = 780
    for z in ["Kostenvoranschlag Nr. 2026123", "Artikelnummer Bezeichnung Menge Preis € USt. Gesamt €"] + zeilen \
            + ["Nettobetrag 699,97 €", "Gesamtbetrag 832,96 €"]:
        blatt.setFont("Helvetica", 12)
        blatt.drawString(40, y, z)
        y -= 24
    blatt.save()
    return puffer.getvalue()


OSWALD_ZEILEN = ["31299415 Gehäuse rechts 1,00 Stck 428,24 V 428,24",
                 "31299663 Dichtung, Rückleuchte 2,00 Stck 25,73 V 51,46",
                 "A 000 420 12 20 Bremsscheibe vorne 1,00 Stck 1.234,50 V 1.234,50"]


# --- Erkennen ------------------------------------------------------------------------------

def test_pdf_zeilen_erkennen():
    ergebnis = pi.datei_lesen("kva.pdf", pdf_mit_zeilen(OSWALD_ZEILEN))
    assert ergebnis.quelle == "PDF"
    zeilen = [(z.artikelnummer, z.bezeichnung, z.preis_cent, z.einheit) for z in ergebnis.zeilen]
    assert zeilen == [("31299415", "Gehäuse rechts", 42824, "Stück"),
                      ("31299663", "Dichtung, Rückleuchte", 2573, "Stück"),
                      ("A 000 420 12 20", "Bremsscheibe vorne", 123450, "Stück")]


def test_eigenes_kva_pdf_wird_erkannt():
    """Unsere eigenen KVA-PDFs (mit Pos.-Spalte und umgebrochener Artikelnummer)."""
    text = """Pos. Art.-Nr. Bezeichnung Menge Einzelpreis Gesamt
1 0 986 494 712 Bremsbeläge vorne 1 Satz 55,00 € 55,00 €
3 Bremsbeläge vorne wechseln 12 AW 15,82 € 189,84 €
5 32 21 6 774
336
Spurstangenkopf links 1 Stück 39,90 € 39,90 €
Summe netto 341,74 €"""
    zeilen = pi.aus_text(text)
    assert [(z.artikelnummer, z.bezeichnung, z.preis_cent, z.art) for z in zeilen] == [
        ("0 986 494 712", "Bremsbeläge vorne", 5500, "teil"),
        ("", "Bremsbeläge vorne wechseln", 1582, "arbeit"),
        ("32 21 6 774 336", "Spurstangenkopf links", 3990, "teil")]


def test_texterkennung_ohne_komma_rechnet_aus_gesamt():
    zeilen = pi.aus_text("31299415 Gehäuse rechts 2,00 Stck 42824 V 856,48")
    assert zeilen[0].preis_cent == 42824


def test_csv_mit_kopfzeile_und_semikolon():
    daten = ("Art.-Nr.;Bezeichnung;Einheit;VK netto\n"
             "0 242 236 565;Zündkerze;Stk;12,50\n"
             ";Motoröl 5W-30;Ltr;14,90\n"
             "leer;;;\n").encode("cp1252")
    zeilen = pi.datei_lesen("preise.csv", daten).zeilen
    assert [(z.artikelnummer, z.bezeichnung, z.einheit, z.preis_cent) for z in zeilen] == [
        ("0 242 236 565", "Zündkerze", "Stück", 1250), ("", "Motoröl 5W-30", "Liter", 1490)]


def test_excel_mit_zahlen_und_ohne_kopfzeile():
    mappe = Workbook()
    blatt = mappe.active
    blatt.append([31299415, "Gehäuse rechts", 428.24])
    blatt.append([31299663, "Dichtung Rückleuchte", 25.7])
    puffer = io.BytesIO()
    mappe.save(puffer)
    zeilen = pi.datei_lesen("liste.xlsx", puffer.getvalue()).zeilen
    assert [(z.artikelnummer, z.bezeichnung, z.preis_cent) for z in zeilen] == [
        ("31299415", "Gehäuse rechts", 42824), ("31299663", "Dichtung Rückleuchte", 2570)]


def test_unbekanntes_format_und_leere_datei():
    for name, daten, text in [("a.docx", b"hallo", "Dateiformat"), ("a.pdf", b"", "leer"),
                              ("a.xls", b"\xd0\xcf", ".xlsx"), ("a.csv", b"nur;text\nohne;preis", "Spalten")]:
        try:
            pi.datei_lesen(name, daten)
            raise AssertionError("haette einen Fehler geben muessen")
        except pi.ImportFehler as fehler:
            assert text in str(fehler)


def test_scan_ohne_tesseract_freundliche_meldung(monkeypatch):
    monkeypatch.setattr(pi, "tesseract_pfad", lambda: None)
    scan = scan_pdf()
    try:
        pi.datei_lesen("scan.pdf", scan)
        raise AssertionError("haette einen Fehler geben muessen")
    except pi.ImportFehler as fehler:
        assert "Tesseract" in str(fehler) and "TESSERACT-ANLEITUNG" in str(fehler)


def scan_pdf() -> bytes:
    """Ein PDF, das nur ein Bild enthaelt (wie vom Scanner)."""
    bild = next(pi.pdf_als_bilder(pdf_mit_zeilen(OSWALD_ZEILEN[:1])))
    puffer = io.BytesIO()
    bild.convert("RGB").save(puffer, format="PDF")
    return puffer.getvalue()


def test_scan_mit_texterkennung():
    """Mit Tesseract: Zeile wird gelesen. Ohne Tesseract (z. B. frischer Laptop): freundliche Meldung."""
    if pi.tesseract_pfad() is None:
        try:
            pi.datei_lesen("scan.pdf", scan_pdf())
        except pi.ImportFehler as fehler:
            assert "Tesseract" in str(fehler)
        return
    ergebnis = pi.datei_lesen("scan.pdf", scan_pdf())
    assert ergebnis.quelle == "Texterkennung (Scan)" and "prüfen" in ergebnis.hinweis
    assert ergebnis.zeilen[0].artikelnummer == "31299415"
    assert ergebnis.zeilen[0].preis_cent == 42824


# --- Seiten: Vorschau und Uebernehmen --------------------------------------------------------

def test_vorschau_speichert_noch_nichts_und_uebernehmen_speichert(client, session, werkstatt):
    vorhanden = Preisposition(werkstatt_id=werkstatt.id, bezeichnung="Gehäuse rechts",
                              artikelnummer="31 299 415", preis_cent=40000)
    session.add(vorhanden)
    session.commit()

    assert "Datei hier hineinziehen" in client.get("/meister/preisliste/import").text
    seite = client.post("/meister/preisliste/import",
                        files={"datei": ("kva.pdf", pdf_mit_zeilen(OSWALD_ZEILEN), "application/pdf")})
    assert seite.status_code == 200
    assert "3 Zeilen" in seite.text and "Preis wird geändert (bisher 400,00 €)" in seite.text
    assert len(session.exec(select(Preisposition)).all()) == 1  # noch nichts gespeichert

    # Chef korrigiert den Preis der Dichtung und nimmt die Bremsscheibe nicht
    antwort = client.post("/meister/preisliste/import/uebernehmen", data={
        "nehmen": ["0", "1"],
        "bezeichnung": ["Gehäuse rechts", "Dichtung Rückleuchte", "Bremsscheibe vorne"],
        "artikelnummer": ["31299415", "31299663", "A 000 420 12 20"],
        "preis": ["428,24", "26,00", "1.234,50"],
        "einheit": ["Stück", "Stück", "Stück"],
        "art": ["teil", "teil", "teil"],
        "vorhanden_id": [str(vorhanden.id), "", ""]})
    assert "Import übernommen: 1 neu, 1 Preis geändert" in antwort.text
    session.refresh(vorhanden)
    assert vorhanden.preis_cent == 42824
    neu = session.exec(select(Preisposition).where(Preisposition.id != vorhanden.id)).all()
    assert [(p.bezeichnung, p.preis_cent, p.art) for p in neu] == [
        ("Dichtung Rückleuchte", 2600, Positionsart.TEIL)]


def test_import_fehler_wird_freundlich_angezeigt(client):
    seite = client.post("/meister/preisliste/import", files={"datei": ("brief.docx", b"x", "application/x")})
    assert seite.status_code == 200 and "Dateiformat kenne ich nicht" in seite.text


def test_gleiche_zeile_mit_gleichem_preis_ist_abgewaehlt(client, session, werkstatt):
    session.add(Preisposition(werkstatt_id=werkstatt.id, bezeichnung="Gehäuse rechts",
                              artikelnummer="31299415", preis_cent=42824))
    session.commit()
    seite = client.post("/meister/preisliste/import",
                        files={"datei": ("kva.pdf", pdf_mit_zeilen(OSWALD_ZEILEN), "application/pdf")}).text
    assert "Schon in der Preisliste (gleicher Preis)" in seite
    assert 'name="nehmen" value="0" checked' not in seite
    assert 'name="nehmen" value="1" checked' in seite


def test_nur_chef_darf_importieren(client, session, werkstatt):
    tom = als_mitarbeiter(session, werkstatt)
    assert tom.get("/meister/preisliste/import").status_code == 403
    assert tom.post("/meister/preisliste/import/uebernehmen",
                    data={"nehmen": ["0"], "bezeichnung": ["X"], "preis": ["1"]}).status_code == 403
    assert "Preisliste importieren" not in tom.get("/meister/preisliste").text


# --- Tesseract finden (Windows: "fuer alle" oder "nur fuer mich" installiert) ------------------

def test_tesseract_im_appdata_ordner_wird_gefunden(monkeypatch, tmp_path):
    """Installer-Auswahl "Install just for me" legt Tesseract unter AppData ab, nicht in Programme."""
    exe = tmp_path / "Programs" / "Tesseract-OCR" / "tesseract.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("TESSERACT_PFAD", raising=False)
    monkeypatch.setattr(pi.shutil, "which", lambda name: None)
    monkeypatch.setattr(pi, "_env_datei_wert", lambda name: "")
    assert pi.tesseract_pfad() == str(exe)


def test_tesseract_pfad_aus_env_datei(monkeypatch, tmp_path):
    exe = tmp_path / "eigen" / "tesseract.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"")
    monkeypatch.delenv("TESSERACT_PFAD", raising=False)
    monkeypatch.setattr(pi, "_env_datei_wert", lambda name: str(exe))
    assert pi.tesseract_kandidaten()[0] == str(exe)
    assert pi.tesseract_pfad() == str(exe)


def test_ohne_deutsch_klare_meldung(monkeypatch):
    monkeypatch.setattr(pi, "tesseract_pfad", lambda: "/irgendwo/tesseract")
    monkeypatch.setattr(pi, "tesseract_sprachen", lambda pfad: ["eng", "osd"])
    try:
        pi.texterkennung([])
        raise AssertionError("haette einen Fehler geben muessen")
    except pi.ImportFehler as fehler:
        assert "ohne deutsche Sprache" in str(fehler)


def test_pruef_befehl_laeuft(capsys):
    from app import tesseract_pruefen
    tesseract_pruefen.main()
    ausgabe = capsys.readouterr().out
    assert "Gesucht an diesen Stellen" in ausgabe


# --- Fotos: PNG, JPG, iPhone-HEIC, Datei ohne Endung ------------------------------------------

def foto(format_name: str) -> bytes:
    """Bildschirmfoto eines KVA (kleiner als ein Handyfoto) im gewuenschten Format."""
    bild = next(pi.pdf_als_bilder(pdf_mit_zeilen(OSWALD_ZEILEN[:1]))).convert("RGB")
    bild = bild.resize((bild.width // 3, bild.height // 3))  # ~830 Pixel breit wie ein Screenshot
    if format_name == "HEIF":
        from pillow_heif import register_heif_opener
        register_heif_opener()
    puffer = io.BytesIO()
    bild.save(puffer, format=format_name)
    return puffer.getvalue()


def test_fotos_werden_als_bild_erkannt():
    for name, daten in [("a.PNG", foto("PNG")), ("a.jpg", foto("JPEG")), ("IMG_1.HEIC", foto("HEIF")),
                        ("ohne_endung", foto("PNG"))]:
        assert pi.ist_bild(name.lower(), daten), name
        bild = pi.bild_oeffnen(daten)
        assert bild.width >= 1600  # kleine Bilder werden fuer die Texterkennung vergroessert


def test_foto_import_png_und_heic():
    for name, daten in [("kva.png", foto("PNG")), ("IMG_0001.heic", foto("HEIF"))]:
        if pi.tesseract_pfad() is None:  # Laptop ohne Tesseract: freundliche Meldung statt Absturz
            try:
                pi.datei_lesen(name, daten)
            except pi.ImportFehler as fehler:
                assert "Tesseract" in str(fehler)
            continue
        ergebnis = pi.datei_lesen(name, daten)
        assert ergebnis.quelle == "Texterkennung (Foto)"
        assert ergebnis.zeilen[0].artikelnummer == "31299415", name
        assert ergebnis.zeilen[0].preis_cent == 42824, name


def test_foto_ueber_die_seite(client):
    seite = client.post("/meister/preisliste/import", files={"datei": ("kva.png", foto("PNG"), "image/png")})
    assert seite.status_code == 200
    assert ("Gehäuse rechts" in seite.text) or ("Tesseract" in seite.text)
