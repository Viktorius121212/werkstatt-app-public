# Werkstatt-App

Web-App fuer kleine Kfz- und Motorradwerkstaetten:
Auftrag → Befund → KI-Kostenvoranschlag → Freigabe durch Kunden → Rechnung.

**Stand: Baustein 3** – Meister-Oberflaeche im Browser (auch Handy).

## Was liegt wo?

| Datei | Was sie macht |
|---|---|
| `app/main.py` | Startpunkt der Web-App (FastAPI). Startseite `/` und `/werkstaetten`. |
| `app/modelle.py` | Die Datenbank-Tabellen: Werkstatt, Kunde, Fahrzeug, Auftrag, Preisposition. |
| `app/datenbank.py` | Verbindung zur Datenbank (SQLite-Datei `werkstatt.db`). |
| `app/ki.py` | Fragt die KI (Bionic, spaeter Claude) nach einem Vorschlag. Ohne KI: Stichwortsuche. |
| `app/kva.py` | Macht aus dem Vorschlag einen KVA-Entwurf mit Preisen aus der Preisliste, rechnet Summen. |
| `app/routen_kva.py` | API-Endpunkte: KVA erzeugen, Positionen aendern/hinzufuegen/loeschen, freigeben. |
| `app/routen_oberflaeche.py` | Baustein 3: die Webseiten fuer den Meister unter `/meister`. |
| `app/kundenlink.py` | Baustein 4: geheimer Link, Text fuer WhatsApp/E-Mail, WhatsApp-Link. |
| `app/routen_kunde.py` | Baustein 4: Kundenseite `/k/<link>` (ohne Login): Freigeben oder Ablehnen. |
| `app/email_versand.py` | Baustein 4: E-Mail ueber SMTP (Absender = Werkstattname, Antwort an Werkstatt). |
| `app/rechnung.py` | Baustein 5: Rechnung mit fortlaufender Nummer, PDF mit allen Pflichtangaben. |
| `app/routen_rechnung.py` | Baustein 5: Rechnung erstellen, Liste, PDF-Download. |
| `app/routen_verwaltung.py` | Neuer Auftrag, Kunde/Fahrzeug bearbeiten, Preisliste, Einstellungen (Stammdaten). |
| `app/vorlagen.py` | Gemeinsame Helfer fuer alle HTML-Seiten (Euro-Format, deutsche Uhrzeit). |
| `app/templates/` | HTML-Schablonen (Jinja2) fuer die Seiten: Auftragsliste, Auftrag, KVA. |
| `app/static/` | `stil.css` (Aussehen) und `kva.js` (Summen sofort rechnen, speichern). |
| `app/beispieldaten.py` | Fuellt die Datenbank mit Testdaten zum Ausprobieren. |
| `tests/` | Automatische Tests (pruefen, ob alles funktioniert). |
| `requirements.txt` | Liste der Bibliotheken, die installiert werden muessen. |

## Starten unter Windows mit PyCharm

1. **Projekt holen:** PyCharm → *File → New → Project from Version Control* →
   URL `https://github.com/Viktorius121212/werkstatt-app` → *Clone*.
2. **Python-Umgebung:** PyCharm fragt meist von selbst nach einer virtuellen Umgebung (`.venv`) → *OK*.
   Falls nicht: *File → Settings → Project → Python Interpreter → Add Interpreter → Virtualenv*.
3. **Bibliotheken installieren:** Unten in PyCharm das *Terminal* oeffnen und eingeben:
   ```
   pip install -r requirements.txt
   ```
4. **Testdaten anlegen** (einmalig):
   ```
   python -m app.beispieldaten
   ```
5. **App starten:**
   ```
   python -m uvicorn app.main:app --reload
   ```
   Dann im Browser oeffnen:
   - http://127.0.0.1:8000 → "Werkstatt-App laeuft"
   - http://127.0.0.1:8000/werkstaetten → die Musterwerkstatt
   - http://127.0.0.1:8000/meister → **Meister-Oberflaeche** (Auftraege, KVA)
   - http://127.0.0.1:8000/docs → automatische Doku zum Ausprobieren

   Beenden mit `Strg + C` im Terminal.
6. **Tests laufen lassen:**
   ```
   pytest
   ```
   Am Ende sollte `19 passed` stehen.

## Wissenswert

- **Geld in Cent:** Preise sind ganze Zahlen in Cent (12,50 EUR = `1250`), damit es keine Rundungsfehler gibt.
- **Mandanten:** Jede Tabelle hat `werkstatt_id`, damit die Daten der Werkstaetten getrennt bleiben.
- **Datenbank neu anfangen:** Einfach die Datei `werkstatt.db` loeschen. Beim naechsten Start wird sie leer neu angelegt.

## KI einstellen (Baustein 2)

Standard: Bionic auf dem Laptop unter `http://localhost:1235/v1`.
Andere Werte in PowerShell vor dem Start setzen:
```
$env:KI_MODELL = "name-wie-in-bionic-angezeigt"
$env:KI_URL = "http://localhost:1235/v1"
$env:KI_AKTIV = "0"     # KI aus -> nur Stichwortsuche
```
Laeuft keine KI, wird automatisch die Stichwortsuche benutzt (`quelle: "ohne_ki"`).
