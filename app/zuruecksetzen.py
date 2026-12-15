"""
Test-Datenbank neu anlegen: alte Datei loeschen, Beispieldaten neu einspielen.

Starten mit (Server vorher mit Strg + C stoppen):   python -m app.zuruecksetzen

Nur fuer die SQLite-Datei auf dem eigenen Laptop. Auf dem Server (PostgreSQL)
macht der Befehl absichtlich nichts, damit keine echten Daten verloren gehen.
"""

import sys
from pathlib import Path

from app.datenbank import DATENBANK_URL, engine


def zuruecksetzen() -> None:
    if not DATENBANK_URL.startswith("sqlite:///"):
        print("Das geht nur mit der Test-Datei (SQLite). Auf dem Server wird nichts geloescht.")
        sys.exit(1)

    datei = Path(DATENBANK_URL.removeprefix("sqlite:///"))
    engine.dispose()  # eigene Verbindungen schliessen
    if datei.exists():
        try:
            datei.unlink()
        except PermissionError:
            print("Die Datei ist noch geöffnet. Bitte zuerst den Server mit Strg + C stoppen.")
            sys.exit(1)
        print(f"Alte Datenbank {datei} gelöscht.")

    from app.beispieldaten import beispieldaten_anlegen

    beispieldaten_anlegen()
    print("Fertig. Jetzt den Server starten:  python -m uvicorn app.main:app --reload")


if __name__ == "__main__":
    zuruecksetzen()
