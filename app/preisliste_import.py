"""
Preisliste importieren: Datei reinziehen -> Zeilen erkennen -> Vorschau -> Uebernehmen.

Bild dazu: Der Azubi bekommt einen Stapel alter Zettel (Excel-Liste, CSV,
alter KVA oder alte Rechnung als PDF, eingescanntes Blatt) und schreibt die
Teile mit Artikelnummer und Preis heraus. Der Chef schaut die Liste durch,
korrigiert, und erst dann kommt sie in die Preisliste.

Was geht:
  - Excel (.xlsx) und CSV: Spalten werden an der Kopfzeile erkannt
    (Artikelnummer, Bezeichnung, Preis, Einheit), sonst am Inhalt.
  - PDF mit Text (z. B. KVA oder Rechnung aus dem Werkstattprogramm)
  - PDF als Bild (Scan) und Fotos (.jpg/.png): Texterkennung mit Tesseract.
    Tesseract ist kostenlos und laeuft auf dem eigenen Rechner (keine Kosten pro Bild).
    Anleitung: docs/TESSERACT-ANLEITUNG.md

Alles hier ist "nur lesen": In die Datenbank schreibt erst routen_verwaltung.py,
wenn der Chef auf "Übernehmen" klickt.
"""

import csv
import io
import os
import re
import shutil
from dataclasses import dataclass, field
from typing import Optional

MAX_ZEILEN = 500
MAX_BYTES = 15 * 1024 * 1024  # 15 MB


class ImportFehler(Exception):
    """Freundliche Meldung fuer den Nutzer (kein technischer Text)."""


@dataclass
class Zeile:
    bezeichnung: str
    preis_cent: int
    artikelnummer: str = ""
    einheit: str = "Stück"
    art: str = "teil"          # "teil" oder "arbeit"
    nehmen: bool = True        # Haken in der Vorschau
    hinweis: str = ""          # z. B. "Preis wird geändert (vorher 12,00 €)"
    vorhanden_id: Optional[int] = None  # gibt es den Eintrag schon in der Preisliste?


@dataclass
class Ergebnis:
    zeilen: list[Zeile] = field(default_factory=list)
    quelle: str = ""           # "Excel", "CSV", "PDF", "Texterkennung (Scan)"
    hinweis: str = ""          # z. B. "Bitte genau prüfen, Texterkennung macht Fehler"


# --- Zahlen und Einheiten ---------------------------------------------------------------

PREIS_MUSTER = re.compile(r"-?\d{1,3}(?:\.\d{3})*,\d{2}|-?\d+,\d{2}|-?\d+\.\d{2}|-?\d+")


def preis_in_cent(wert) -> Optional[int]:
    """'1.234,50 €' -> 123450, '12.50' -> 1250, 12.5 (aus Excel) -> 1250. Unsinn -> None."""
    if wert is None or wert == "":
        return None
    if isinstance(wert, (int, float)):
        return round(float(wert) * 100)
    text = str(wert).replace("€", "").replace("EUR", "").replace("\u00a0", "").replace(" ", "").strip()
    if not text:
        return None
    if "," in text:  # deutsch: 1.234,50
        text = text.replace(".", "").replace(",", ".")
    elif text.count(".") > 1:  # 1.234.567 -> Tausenderpunkte
        text = text.replace(".", "")
    try:
        return round(float(text) * 100)
    except ValueError:
        return None


EINHEITEN = {
    "stck": "Stück", "stk": "Stück", "st": "Stück", "stück": "Stück", "stueck": "Stück",
    "pc": "Stück", "pcs": "Stück", "x": "Stück",
    "l": "Liter", "ltr": "Liter", "liter": "Liter",
    "satz": "Satz", "set": "Satz", "paar": "Paar", "m": "Meter", "meter": "Meter",
    "kg": "kg", "g": "g", "ml": "ml", "pck": "Packung", "pack": "Packung", "packung": "Packung",
    "std": "Std", "h": "Std", "stunde": "Std", "stunden": "Std", "aw": "AW",
    "pausch": "Pauschale", "pauschale": "Pauschale", "psch": "Pauschale",
}


def einheit_normal(text: str) -> str:
    text = (text or "").strip().rstrip(".")
    return EINHEITEN.get(text.lower(), text[:20] or "Stück")


def art_aus_einheit(einheit: str) -> str:
    return "arbeit" if einheit in ("Std", "AW") else "teil"


# --- 1) Tabellen: Excel und CSV ---------------------------------------------------------

SPALTEN = {
    # erkennbare Woerter in der Kopfzeile -> Feld (Reihenfolge = Vorrang)
    "bezeichnung": ["bezeichnung", "beschreibung", "artikeltext", "text", "name", "produkt", "leistung"],
    "artikelnummer": ["artikelnummer", "artikel-nr", "art.-nr", "art-nr", "artnr", "art.nr", "teilenummer",
                      "teile-nr", "teilenr", "ersatzteilnummer", "sachnummer", "sku", "nummer", "nr"],
    "preis": ["einzelpreis", "e-preis", "ep", "vk", "verkaufspreis", "preis netto", "nettopreis", "preis", "netto",
              "betrag"],
    "einheit": ["einheit", "me", "mengeneinheit", "eh"],
}


def _spalten_aus_kopf(kopf: list[str]) -> dict[str, int]:
    """Welche Spalte ist was? Anhand der Kopfzeile. Leeres Dict = keine Kopfzeile."""
    namen = [str(k or "").strip().lower() for k in kopf]
    gefunden: dict[str, int] = {}
    for feld_name, woerter in SPALTEN.items():
        for wort in woerter:
            for i, n in enumerate(namen):
                if i in gefunden.values() or not n:
                    continue
                kurz = len(wort) <= 3  # "ep", "nr", "me": nur als ganzes Wort
                treffer = (n == wort or n.rstrip(".") == wort or n.split()[0].rstrip(".:") == wort) if kurz \
                    else wort in n
                if treffer and "gesamt" not in n and "summe" not in n:
                    gefunden[feld_name] = i
                    break
            if feld_name in gefunden:
                break
    if "bezeichnung" in gefunden and "preis" in gefunden:
        return gefunden
    return {}


def _spalten_aus_inhalt(zeilen: list[list]) -> dict[str, int]:
    """Keine Kopfzeile: Spalte mit den meisten Preisen = Preis, laengster Text = Bezeichnung."""
    breite = max((len(z) for z in zeilen), default=0)
    preise, texte, codes = [0] * breite, [0] * breite, [0] * breite
    for z in zeilen[:50]:
        for i, wert in enumerate(z):
            text = str(wert if wert is not None else "").strip()
            if not text:
                continue
            if isinstance(wert, int) and abs(wert) > 99999:
                codes[i] += 1  # 31299415 = Artikelnummer, kein Preis
            elif isinstance(wert, (int, float)) or re.fullmatch(r"-?[\d.]+,\d{2}\s*€?|\d+\.\d{2}", text):
                preise[i] += 1
            elif re.search(r"[a-zäöüß]{3}", text, re.I):
                texte[i] += len(text)
            if re.fullmatch(r"[A-Z0-9][A-Z0-9 .\-/]{2,}", text) and re.search(r"\d", text):
                codes[i] += 1
    if not any(preise) or not any(texte):
        return {}
    spalten = {"bezeichnung": texte.index(max(texte))}
    # Rechteste Preisspalte ist oft "Gesamt" -> die erste Preis-Spalte nehmen
    for i, anzahl in enumerate(preise):
        if anzahl and anzahl >= max(preise) / 2 and i != spalten["bezeichnung"]:
            spalten["preis"] = i
            break
    if max(codes) and codes.index(max(codes)) not in spalten.values():
        spalten["artikelnummer"] = codes.index(max(codes))
    return spalten if "preis" in spalten else {}


def aus_tabelle(zeilen: list[list]) -> list[Zeile]:
    zeilen = [z for z in zeilen if any(str(w or "").strip() for w in z)]
    if not zeilen:
        return []
    start = 0
    spalten = {}
    for i, z in enumerate(zeilen[:15]):  # Kopfzeile in den ersten 15 Zeilen suchen
        spalten = _spalten_aus_kopf(z)
        if spalten:
            start = i + 1
            break
    if not spalten:
        spalten = _spalten_aus_inhalt(zeilen)
    if not spalten:
        raise ImportFehler("In der Tabelle wurden keine Spalten für Bezeichnung und Preis gefunden. "
                           "Tipp: Eine Kopfzeile mit „Bezeichnung“ und „Preis“ hilft.")

    def zelle(z, name):
        i = spalten.get(name)
        return z[i] if i is not None and i < len(z) else None

    ergebnis = []
    for z in zeilen[start:]:
        bezeichnung = str(zelle(z, "bezeichnung") or "").strip()
        preis = preis_in_cent(zelle(z, "preis"))
        if not bezeichnung or preis is None:
            continue
        artnr = zelle(z, "artikelnummer")
        if isinstance(artnr, float) and artnr.is_integer():
            artnr = int(artnr)  # Excel macht aus 31299415 gern 31299415.0
        einheit = einheit_normal(str(zelle(z, "einheit") or "Stück"))
        ergebnis.append(Zeile(bezeichnung=bezeichnung[:200], preis_cent=preis,
                              artikelnummer=str(artnr or "").strip()[:60],
                              einheit=einheit, art=art_aus_einheit(einheit)))
    return ergebnis


def lies_csv(daten: bytes) -> list[Zeile]:
    for kodierung in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = daten.decode(kodierung)
            break
        except UnicodeDecodeError:
            continue
    try:
        trenner = csv.Sniffer().sniff(text[:5000], delimiters=";,\t|").delimiter
    except csv.Error:
        trenner = ";"
    return aus_tabelle(list(csv.reader(io.StringIO(text), delimiter=trenner)))


def lies_excel(daten: bytes) -> list[Zeile]:
    from openpyxl import load_workbook  # erst hier laden: braucht man selten
    try:
        mappe = load_workbook(io.BytesIO(daten), read_only=True, data_only=True)
    except Exception:
        raise ImportFehler("Die Excel-Datei konnte nicht geöffnet werden. Bitte als .xlsx speichern "
                           "(alte .xls-Dateien in Excel öffnen und „Speichern unter“ → .xlsx).")
    ergebnis = []
    for blatt in mappe.worksheets:
        try:
            ergebnis += aus_tabelle([list(z) for z in blatt.iter_rows(values_only=True)])
        except ImportFehler:
            continue  # leeres oder anderes Blatt
    if not ergebnis:
        raise ImportFehler("In der Excel-Datei wurden keine Spalten für Bezeichnung und Preis gefunden. "
                           "Tipp: Eine Kopfzeile mit „Bezeichnung“ und „Preis“ hilft.")
    return ergebnis


# --- 2) Text: PDF-Text oder Texterkennung -----------------------------------------------

# Hinten an der Zeile: Menge, Einheit, Einzelpreis [Steuerkennz.] [Gesamt] [€]
# z. B. "31299415 Gehäuse rechts 1,00 Stck 428,24 V"
#       "1 0 986 494 712 Bremsbeläge vorne 1 Satz 55,00 € 55,00 €"
BETRAG = r"\d{1,3}(?:\.\d{3})*,\d{2}"
STEUER = r"(?:\s+[A-Z]{1,2})?"   # Steuerkennzeichen wie "V" (volle USt) - wird ignoriert
ZEILEN_MUSTER = re.compile(
    rf"^(?P<vorne>.+?)\s+(?P<menge>\d+(?:[.,]\d+)?)\s+"
    rf"(?P<einheit>(?![A-Z]\b)[A-Za-zÄÖÜäöüß]{{1,12}}\.?)\s+"   # Einheit, aber nicht "V" (Steuer)
    rf"(?P<preis>{BETRAG}|\d+)\s*(?:€|EUR)?{STEUER}"
    rf"(?:\s+(?P<gesamt>{BETRAG})\s*(?:€|EUR)?)?{STEUER}\s*$")


def _einzelpreis(treffer) -> Optional[int]:
    """Einzelpreis in Cent. Hat die Texterkennung das Komma verschluckt ("42824"),
    rechnen wir ihn aus Gesamtpreis / Menge aus."""
    if "," in treffer["preis"]:
        return preis_in_cent(treffer["preis"])
    if treffer["gesamt"]:
        menge = float(treffer["menge"].replace(",", "."))
        if menge > 0:
            return round(preis_in_cent(treffer["gesamt"]) / menge)
    return None


def _ist_artikelnummer_teil(wort: str) -> bool:
    """'31299415', '0', '986', '5Q0698151', 'A000-420' ja; 'DOT', 'vorne' nein."""
    if re.fullmatch(r"-?[\d.]*\d,\d{1,2}", wort):  # 79,10 = ein Betrag, keine Nummer
        return False
    return bool(re.search(r"\d", wort)) and not re.search(r"[a-zäöüß]", wort) and len(wort) <= 20


def aus_text(text: str) -> list[Zeile]:
    """Positionszeilen aus dem Text eines KVA/einer Rechnung herausholen."""
    zeilen = [z.strip() for z in text.replace("\u00a0", " ").splitlines()]
    mit_pos = any(re.match(r"^pos\.?\b", z, re.I) for z in zeilen)  # Spalte "Pos." vorne?
    ergebnis: list[Zeile] = []
    vorher = ""  # umgebrochene Artikelnummer ("5 32 21 6 774" / "336" / "Spurstangenkopf ...")
    for z in zeilen:
        z = re.sub(r"\s+", " ", z)
        if not z:
            continue
        treffer = ZEILEN_MUSTER.match((vorher + " " + z).strip())
        if not treffer:
            nur_nummern = all(_ist_artikelnummer_teil(w) for w in z.split()) and len(z) <= 30
            vorher = (vorher + " " + z).strip() if nur_nummern else ""
            continue
        vorher = ""
        einheit = einheit_normal(treffer["einheit"])
        woerter = treffer["vorne"].split()
        if mit_pos and woerter and woerter[0].isdigit() and len(woerter[0]) <= 3:
            woerter = woerter[1:]  # laufende Nummer weg
        artnr = []
        # Mercedes & Co.: "A 000 420 12 20" - ein Buchstabe vorne gehoert zur Nummer
        if len(woerter) > 2 and re.fullmatch(r"[A-Z]", woerter[0]) and _ist_artikelnummer_teil(woerter[1]):
            artnr.append(woerter.pop(0))
        while woerter and _ist_artikelnummer_teil(woerter[0]) and len(woerter) > 1:
            artnr.append(woerter.pop(0))
        bezeichnung = " ".join(woerter).strip(" -·_|.,;:")  # Kruemel der Texterkennung weg
        preis = _einzelpreis(treffer)
        if not re.search(r"[A-Za-zÄÖÜäöüß]{2}", bezeichnung) or preis is None:
            continue
        ergebnis.append(Zeile(bezeichnung=bezeichnung[:200], preis_cent=preis,
                              artikelnummer=" ".join(artnr)[:60], einheit=einheit,
                              art=art_aus_einheit(einheit)))
    return ergebnis


def pdf_text(daten: bytes) -> str:
    from pypdf import PdfReader
    try:
        leser = PdfReader(io.BytesIO(daten))
        return "\n".join(seite.extract_text() or "" for seite in leser.pages[:30])
    except Exception:
        raise ImportFehler("Die PDF-Datei konnte nicht gelesen werden (beschädigt oder mit Passwort geschützt?).")


# --- 3) Texterkennung (OCR) mit Tesseract ------------------------------------------------

TESSERACT_FEHLT = ("Diese Datei ist ein Scan oder Foto. Zum Auslesen braucht der Rechner das kostenlose "
                   "Programm „Tesseract“ (Texterkennung). Es wurde auf diesem Rechner nicht gefunden. "
                   "Prüfen: im PyCharm-Terminal „python -m app.tesseract_pruefen“ eingeben, das zeigt, wo "
                   "gesucht wurde und was fehlt. Anleitung: docs/TESSERACT-ANLEITUNG.md. "
                   "Excel-, CSV- und normale PDF-Dateien gehen auch ohne.")
PYTESSERACT_FEHLT = ("Für Scans und Fotos fehlt ein Python-Paket. Bitte die App stoppen (Strg + C), im "
                     "PyCharm-Terminal „pip install -r requirements.txt“ eingeben und die App neu starten.")
DEUTSCH_FEHLT = ("Tesseract ist installiert, aber ohne deutsche Sprache. Bitte die Datei deu.traineddata "
                 "nachrüsten (Anleitung: docs/TESSERACT-ANLEITUNG.md, Abschnitt „Deutsch fehlt“).")

WINDOWS_STANDARD = r"C:\Program Files\Tesseract-OCR\tesseract.exe"


def _env_datei_wert(name: str) -> str:
    """Liest einen Wert aus der Datei .env im Projektordner (falls es sie gibt).
    Lokal unter Windows wird .env sonst nicht automatisch gelesen."""
    datei = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
    try:
        with open(datei, encoding="utf-8-sig") as f:
            for zeile in f:
                schluessel, _, wert = zeile.strip().partition("=")
                if schluessel.strip() == name and not zeile.lstrip().startswith("#"):
                    return wert.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def _windows_registry() -> list[str]:
    """Der Installer von UB Mannheim traegt seinen Ordner in die Windows-Registry ein."""
    try:
        import winreg
    except ImportError:  # kein Windows
        return []
    gefunden = []
    for wurzel in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for schluessel in (r"SOFTWARE\Tesseract-OCR", r"SOFTWARE\WOW6432Node\Tesseract-OCR"):
            try:
                with winreg.OpenKey(wurzel, schluessel) as k:
                    ordner, _ = winreg.QueryValueEx(k, "InstallDir")
                    gefunden.append(os.path.join(ordner, "tesseract.exe"))
            except OSError:
                continue
    return gefunden


def tesseract_kandidaten() -> list[str]:
    """Alle Stellen, an denen wir nach tesseract suchen, in dieser Reihenfolge."""
    orte = []
    eigener = os.getenv("TESSERACT_PFAD", "").strip().strip('"') or _env_datei_wert("TESSERACT_PFAD")
    if eigener:
        orte.append(eigener)
    im_path = shutil.which("tesseract")
    if im_path:
        orte.append(im_path)
    orte += _windows_registry()
    # Windows-Standardordner: fuer alle Benutzer (64/32 Bit) oder "nur fuer mich" (AppData)
    for variable in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        if os.getenv(variable):
            orte.append(os.path.join(os.environ[variable], "Tesseract-OCR", "tesseract.exe"))
    if os.getenv("LOCALAPPDATA"):
        orte.append(os.path.join(os.environ["LOCALAPPDATA"], "Programs", "Tesseract-OCR", "tesseract.exe"))
        orte.append(os.path.join(os.environ["LOCALAPPDATA"], "Tesseract-OCR", "tesseract.exe"))
    orte.append(WINDOWS_STANDARD)
    return list(dict.fromkeys(orte))  # doppelte weg, Reihenfolge bleibt


def tesseract_pfad() -> Optional[str]:
    """Erste Stelle, an der tesseract wirklich liegt, sonst None."""
    for ort in tesseract_kandidaten():
        if os.path.isfile(ort):
            return ort
    return None


def tesseract_sprachen(pfad: str) -> list[str]:
    """Welche Sprachen kennt dieses Tesseract? (z. B. ['deu', 'eng', 'osd'])"""
    import subprocess
    ausgabe = subprocess.run([pfad, "--list-langs"], capture_output=True, text=True, timeout=30)
    zeilen = (ausgabe.stdout + ausgabe.stderr).splitlines()
    return [z.strip() for z in zeilen if z.strip() and " " not in z.strip() and ":" not in z]


def texterkennung(bilder) -> str:
    try:
        import pytesseract
    except ImportError:
        raise ImportFehler(PYTESSERACT_FEHLT)
    pfad = tesseract_pfad()
    if not pfad:
        raise ImportFehler(TESSERACT_FEHLT)
    try:
        if "deu" not in tesseract_sprachen(pfad):
            raise ImportFehler(DEUTSCH_FEHLT)
    except (OSError, ValueError):
        raise ImportFehler(TESSERACT_FEHLT)
    pytesseract.pytesseract.tesseract_cmd = pfad
    texte = []
    for bild in bilder:
        try:
            # psm 6 = "ein Block Text": haelt Tabellenzeilen zusammen
            texte.append(pytesseract.image_to_string(bild, lang="deu", config="--psm 6"))
        except pytesseract.TesseractNotFoundError:
            raise ImportFehler(TESSERACT_FEHLT)
        except pytesseract.TesseractError as fehler:
            if "deu" in str(fehler):
                raise ImportFehler(DEUTSCH_FEHLT)
            raise
    return "\n".join(texte)


def pdf_als_bilder(daten: bytes, max_seiten: int = 10):
    import pypdfium2
    dokument = pypdfium2.PdfDocument(daten)
    try:
        for i in range(min(len(dokument), max_seiten)):
            yield dokument[i].render(scale=300 / 72).to_pil()  # 300 dpi: gut fuer Texterkennung
    finally:
        dokument.close()


BILD_ENDUNGEN = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp", ".heic", ".heif", ".gif")


def ist_bild(name: str, daten: bytes) -> bool:
    """Am Namen ODER am Inhalt erkennen (Handys schicken manchmal Dateien ohne Endung)."""
    if name.endswith(BILD_ENDUNGEN):
        return True
    return (daten[:8] == b"\x89PNG\r\n\x1a\n" or daten[:3] == b"\xff\xd8\xff"        # PNG, JPG
            or daten[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1", b"ftyphevc")  # iPhone HEIC
            or (daten[:4] == b"RIFF" and daten[8:12] == b"WEBP"))


def bild_oeffnen(daten: bytes):
    from PIL import Image, ImageOps
    try:
        from pillow_heif import register_heif_opener  # iPhone-Fotos (.heic)
        register_heif_opener()
    except ImportError:
        pass
    try:
        bild = Image.open(io.BytesIO(daten))
        bild = ImageOps.exif_transpose(bild).convert("L")  # Handyfotos richtig drehen, grau
    except Exception:
        raise ImportFehler("Das Bild konnte nicht geöffnet werden. Am besten als JPG oder PNG speichern "
                           "(iPhone: Einstellungen → Kamera → Formate → „Maximale Kompatibilität“).")
    # Kleine Bilder (z. B. Bildschirmfotos) vergroessern: Tesseract liest dann deutlich besser
    if bild.width < 1600:
        faktor = 1600 / bild.width
        bild = bild.resize((1600, round(bild.height * faktor)), Image.LANCZOS)
    return bild


# --- Alles zusammen ---------------------------------------------------------------------

def datei_lesen(dateiname: str, daten: bytes) -> Ergebnis:
    if not daten:
        raise ImportFehler("Die Datei ist leer.")
    if len(daten) > MAX_BYTES:
        raise ImportFehler("Die Datei ist zu groß (höchstens 15 MB).")
    name = (dateiname or "").lower()
    if name.endswith((".xlsx", ".xlsm")) or (daten[:2] == b"PK" and not ist_bild(name, daten)):
        ergebnis = Ergebnis(lies_excel(daten), "Excel")
    elif name.endswith(".xls"):
        raise ImportFehler("Alte .xls-Dateien gehen leider nicht. Bitte in Excel öffnen und als .xlsx speichern.")
    elif name.endswith((".csv", ".txt")):
        ergebnis = Ergebnis(lies_csv(daten), "CSV")
    elif name.endswith(".pdf") or daten[:4] == b"%PDF":
        text = pdf_text(daten)
        if len(re.sub(r"\s", "", text)) >= 30:
            ergebnis = Ergebnis(aus_text(text), "PDF")
        else:  # kein Text drin -> eingescannt
            ergebnis = Ergebnis(aus_text(texterkennung(pdf_als_bilder(daten))), "Texterkennung (Scan)",
                                "Die Zeilen wurden per Texterkennung gelesen. Bitte besonders die Preise "
                                "und Artikelnummern prüfen.")
    elif ist_bild(name, daten):
        ergebnis = Ergebnis(aus_text(texterkennung([bild_oeffnen(daten)])), "Texterkennung (Foto)",
                            "Die Zeilen wurden per Texterkennung gelesen. Bitte besonders die Preise "
                            "und Artikelnummern prüfen.")
    else:
        raise ImportFehler("Dieses Dateiformat kenne ich nicht. Es gehen: Excel (.xlsx), CSV, PDF, "
                           "Scans und Fotos (.jpg, .png, .heic).")
    if not ergebnis.zeilen:
        raise ImportFehler("In der Datei wurden keine Positionen mit Preis gefunden. "
                           "Bei Kostenvoranschlägen und Rechnungen sollten die Zeilen so aussehen: "
                           "„Artikelnummer  Bezeichnung  Menge  Einheit  Preis“.")
    ergebnis.zeilen = ergebnis.zeilen[:MAX_ZEILEN]
    return ergebnis


def mit_preisliste_abgleichen(zeilen: list[Zeile], preisliste) -> None:
    """Gibt es das Teil schon (gleiche Artikelnummer oder gleiche Bezeichnung)? Dann Preis aendern
    statt doppelt anlegen. Doppelte Zeilen in der Datei (gleiches Teil zweimal) nur einmal nehmen."""
    nach_nummer = {normal(p.artikelnummer): p for p in preisliste if p.artikelnummer}
    nach_name = {p.bezeichnung.strip().lower(): p for p in preisliste}
    gesehen = set()
    for z in zeilen:
        schluessel = normal(z.artikelnummer) or z.bezeichnung.strip().lower()
        if schluessel in gesehen:
            z.nehmen = False
            z.hinweis = "Steht schon weiter oben in der Datei"
            continue
        gesehen.add(schluessel)
        alt = (nach_nummer.get(normal(z.artikelnummer)) if z.artikelnummer else None) \
            or nach_name.get(z.bezeichnung.strip().lower())
        if alt is not None:
            z.vorhanden_id = alt.id
            if alt.preis_cent == z.preis_cent:
                z.nehmen = False
                z.hinweis = "Schon in der Preisliste (gleicher Preis)"
            else:
                z.hinweis = f"Schon in der Preisliste: Preis wird geändert (bisher {alt.preis_cent / 100:.2f} €)".replace(".", ",")
        elif z.art == "arbeit":
            z.nehmen = False
            z.hinweis = "Arbeitszeit: läuft normalerweise über Stundensatz/AW, nicht über die Preisliste"


def normal(artikelnummer: Optional[str]) -> str:
    """'0 986 494 712' und '0986494712' sind dieselbe Nummer."""
    return re.sub(r"[\s.\-/]", "", artikelnummer or "").upper()
