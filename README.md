# Werkstatt-App

Web-App fuer kleine Kfz- und Motorradwerkstaetten:
Auftrag → Befund → KI-Kostenvoranschlag → Freigabe durch Kunden → Rechnung.

**Stand: Baustein 1** – Grundgeruest und Datenbank.

## Was liegt wo?

| Datei | Was sie macht |
|---|---|
| `app/main.py` | Startpunkt der Web-App (FastAPI). Startseite `/` und `/werkstaetten`. |
| `app/modelle.py` | Die Datenbank-Tabellen: Werkstatt, Kunde, Fahrzeug, Auftrag, Preisposition. |
| `app/datenbank.py` | Verbindung zur Datenbank (SQLite-Datei `werkstatt.db`). |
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
   uvicorn app.main:app --reload
   ```
   Dann im Browser oeffnen:
   - http://127.0.0.1:8000 → "Werkstatt-App laeuft"
   - http://127.0.0.1:8000/werkstaetten → die Musterwerkstatt
   - http://127.0.0.1:8000/docs → automatische Doku zum Ausprobieren

   Beenden mit `Strg + C` im Terminal.
6. **Tests laufen lassen:**
   ```
   pytest
   ```
   Am Ende sollte `5 passed` stehen.

## Wissenswert

- **Geld in Cent:** Preise sind ganze Zahlen in Cent (12,50 EUR = `1250`), damit es keine Rundungsfehler gibt.
- **Mandanten:** Jede Tabelle hat `werkstatt_id`, damit die Daten der Werkstaetten getrennt bleiben.
- **Datenbank neu anfangen:** Einfach die Datei `werkstatt.db` loeschen. Beim naechsten Start wird sie leer neu angelegt.
