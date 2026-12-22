# Werkstatt-App

Web-App fuer kleine Kfz- und Motorradwerkstaetten:
Auftrag → Befund → KI-Kostenvoranschlag → Freigabe durch Kunden → Rechnung.

**Stand: alle 6 Bausteine fertig** – Auftrag anlegen, KVA mit KI, Kundenlink
(Freigeben/Ablehnen, WhatsApp, E-Mail), Rechnung als PDF, Login, Server-Paket (Docker).

Server einrichten: siehe [docs/SERVER-ANLEITUNG.md](docs/SERVER-ANLEITUNG.md).
Vorfuehren auf dem Laptop (auch Handy im WLAN): siehe [docs/DEMO-ANLEITUNG.md](docs/DEMO-ANLEITUNG.md).

## Was liegt wo?

| Datei | Was sie macht |
|---|---|
| `app/main.py` | Startpunkt der Web-App (FastAPI). Bindet alle Seiten ein. |
| `app/modelle.py` | Die Datenbank-Tabellen: Werkstatt, Kunde, Fahrzeug, Auftrag, Preisliste, KVA, Rechnung, Nutzer. |
| `app/datenbank.py` | Verbindung zur Datenbank (lokal SQLite-Datei `werkstatt.db`, Server PostgreSQL). |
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
| `app/fehlerprotokoll.py` | Technische Fehler aufschreiben (statt sie Werkstatt/Kunden zu zeigen). |
| `app/routen_betreiber.py` | `/betreiber/fehler`: Fehlerprotokoll, nur fuer dich als Betreiber. |
| `app/vorlagen.py` | Gemeinsame Helfer fuer alle HTML-Seiten (Euro-Format, deutsche Uhrzeit). |
| `app/templates/` | HTML-Schablonen (Jinja2) fuer die Seiten: Auftragsliste, Auftrag, KVA. |
| `app/static/` | `stil.css` (Aussehen hell/Carbon), `app.js` (Mikrofon, Live-Aktualisierung, Ladeanzeige), `kva.js` (Summen sofort rechnen, speichern), Schrift Barlow. |
| `app/anmeldung.py` | Baustein 6: Login, Abmelden, "wer ist angemeldet, welche Werkstatt?". |
| `app/sicherheit.py` | Baustein 6: Passwoerter nur als Hash speichern, Login-Cookie. |
| `app/verwaltung.py` | Im Terminal: Werkstatt/Nutzer anlegen, Passwort aendern. |
| `app/beispieldaten.py` | Fuellt die Datenbank mit Testdaten und einem Test-Login. |
| `Dockerfile`, `docker-compose.yml`, `Caddyfile`, `.env.example` | Server-Paket: App + PostgreSQL + HTTPS. |
| `tests/` | Automatische Tests (pruefen, ob alles funktioniert). |
| `requirements.txt` | Liste der Bibliotheken, die installiert werden muessen. |

## Starten unter Windows mit PyCharm

1. **Projekt holen:** PyCharm → *File → New → Project from Version Control* →
   URL `https://github.com/Viktorius121212/werkstatt-app-public` → *Clone*.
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
   Am Ende stehen die Test-Logins (Passwort jeweils `werkstatt123`):
   Hans (Chef) `meister@musterwerkstatt.de`, Tom (Mitarbeiter) `tom@musterwerkstatt.de`
   und der Betreiber `betreiber@werkstatt-app.local` (sieht das Fehlerprotokoll).
5. **App starten:**
   ```
   python -m uvicorn app.main:app --reload
   ```
   Dann im Browser oeffnen:
   - http://127.0.0.1:8000 → Anmeldung, danach **Meister-Oberflaeche**
   - http://127.0.0.1:8000/docs → automatische Doku der API

   Beenden mit `Strg + C` im Terminal.
6. **Tests laufen lassen:**
   ```
   pytest
   ```
   Am Ende sollte `105 passed` stehen.

## Wissenswert

- **Geld in Cent:** Preise sind ganze Zahlen in Cent (12,50 EUR = `1250`), damit es keine Rundungsfehler gibt.
- **Mandanten:** Jede Tabelle hat `werkstatt_id`, damit die Daten der Werkstaetten getrennt bleiben.
- **Updates behalten die Daten:** Beim Start passt die App die Datenbank selbst an neue
  Versionen an (Werkzeug Alembic, Ordner `app/migrationen`). Nichts loeschen noetig.
- **Datenbank neu anfangen (Testdaten):** Server stoppen (`Strg + C`), dann
  `python -m app.zuruecksetzen` und neu starten. Loescht alles und legt die Beispieldaten neu an.
- **Fuer Entwickler:** Nach einer Aenderung in `app/modelle.py` eine neue Migration erzeugen:
  `alembic revision --autogenerate -m "Was geaendert wurde"`.
- **Weitere Werkstatt / Nutzer anlegen:** `python -m app.verwaltung werkstatt` (Hilfe: `python -m app.verwaltung`).
- **Rollen:** Der Chef darf Preisliste und Einstellungen aendern, Mitarbeiter nur ansehen.
  Aendern mit `python -m app.verwaltung rolle`.
- **Betreiber (du):** `python -m app.verwaltung betreiber` → im Menue erscheint „Fehlerprotokoll“.
  Ist E-Mail eingerichtet und `BETREIBER_EMAIL` gesetzt, kommt bei Fehlern zusaetzlich eine E-Mail.
- **Aussehen:** Jeder waehlt unter Einstellungen selbst: Hell (Werkhalle), Dunkel (Carbon) oder Automatisch.
- **Papierkorb:** Geloeschte Auftraege und KVA-Entwuerfe liegen 30 Tage im Reiter „Papierkorb“
  der Auftragsliste und koennen wiederhergestellt werden. Danach sind sie automatisch weg.
  Endgueltig loeschen kann nur der Chef. Gesendete KVAs und Rechnungen werden nie geloescht (nur storniert).
- **Preisliste importieren:** Preisliste → „Preisliste importieren“: Excel, CSV, PDF reinziehen,
  Vorschau pruefen, „Uebernehmen“. Fuer Scans/Fotos braucht es Tesseract: `docs/TESSERACT-ANLEITUNG.md`.

## KI einstellen (Baustein 2)

Standard: Bionic auf dem Laptop unter `http://localhost:1235/v1`.
Andere Werte in PowerShell vor dem Start setzen:
```
$env:KI_MODELL = "name-wie-in-bionic-angezeigt"
$env:KI_URL = "http://localhost:1235/v1"
$env:KI_AKTIV = "0"     # KI aus -> nur Stichwortsuche
$env:KI_TIMEOUT = "300" # so viele Sekunden auf die KI warten (Standard 240)
```
Laeuft keine KI, wird automatisch die Stichwortsuche benutzt (`quelle: "ohne_ki"`). Die Werkstatt
sieht dann „Vorschlag ohne KI-Unterstuetzung erstellt“ und den Knopf „Nochmal mit KI erstellen“.

## E-Mail (Baustein 4)

Ohne Einstellungen gibt es keinen E-Mail-Versand, nur "Link kopieren" und "Per WhatsApp teilen".
Zum Einschalten `SMTP_HOST`, `SMTP_BENUTZER`, `SMTP_PASSWORT`, `SMTP_ABSENDER` setzen
(Erklaerung in `app/email_versand.py` und `docs/SERVER-ANLEITUNG.md`).
