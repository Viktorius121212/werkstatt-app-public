"""
Verbindung zur Datenbank.

Zum Testen nehmen wir SQLite: Die ganze Datenbank ist EINE Datei
(werkstatt.db) im Projektordner. Kein Server, nichts zu installieren.
Auf dem Server setzen wir DATENBANK_URL auf PostgreSQL (siehe docker-compose.yml).
"""

import os
from pathlib import Path

from sqlalchemy import inspect
from sqlmodel import Session, SQLModel, create_engine

# Adresse der Datenbank. Kann ueber eine Umgebungsvariable geaendert werden,
# sonst wird die Datei "werkstatt.db" benutzt.
# Auf dem Server z. B.: postgresql+psycopg://werkstatt:PASSWORT@db:5432/werkstatt
DATENBANK_URL = os.getenv("DATENBANK_URL", "sqlite:///werkstatt.db")
# Manche Anbieter schreiben "postgres://" - SQLAlchemy braucht den langen Namen
if DATENBANK_URL.startswith("postgres://"):
    DATENBANK_URL = DATENBANK_URL.replace("postgres://", "postgresql+psycopg://", 1)
elif DATENBANK_URL.startswith("postgresql://"):
    DATENBANK_URL = DATENBANK_URL.replace("postgresql://", "postgresql+psycopg://", 1)

# Die "engine" ist die Leitung zur Datenbank.
if DATENBANK_URL.startswith("sqlite"):
    # check_same_thread=False braucht SQLite, weil FastAPI mehrere Threads nutzt.
    engine = create_engine(DATENBANK_URL, connect_args={"check_same_thread": False})
else:
    # pool_pre_ping: prueft vor jeder Benutzung, ob die Leitung noch steht
    engine = create_engine(DATENBANK_URL, pool_pre_ping=True)


class DatenbankPasstNicht(Exception):
    """Die Datenbank-Datei stammt von einer alten Version und laesst sich nicht anpassen."""


def alembic_einstellungen():
    from alembic.config import Config

    einstellungen = Config()
    einstellungen.set_main_option("script_location", str(Path(__file__).parent / "migrationen"))
    return einstellungen


def fehlende_spalten(verbindung) -> list[str]:
    """Vergleicht die Datenbank mit modelle.py: Welche Tabellen/Spalten fehlen?"""
    from app import modelle  # noqa: F401

    pruefer = inspect(verbindung)
    vorhanden = set(pruefer.get_table_names())
    fehlt = []
    for tabelle in SQLModel.metadata.sorted_tables:
        if tabelle.name not in vorhanden:
            fehlt.append(f"Tabelle {tabelle.name}")
            continue
        spalten = {s["name"] for s in pruefer.get_columns(tabelle.name)}
        fehlt += [f"{tabelle.name}.{s.name}" for s in tabelle.columns if s.name not in spalten]
    return fehlt


def datenbank_vorbereiten(leitung=None) -> None:
    """Bringt die Datenbank beim Start auf den neuesten Stand. Daten bleiben erhalten.

    Bild dazu: Alembic hat eine Liste mit Umbau-Schritten (app/migrationen/versions).
    In der Datenbank steht, bis zu welchem Schritt schon umgebaut wurde. Beim Start
    werden nur die fehlenden Schritte gemacht. Bei einer neuen Datenbank: alle.

    Sonderfall: Datenbank von VOR der Einfuehrung von Alembic (ohne "alembic_version").
    Passt sie zufaellig genau, merken wir uns "ist auf neuestem Stand". Sonst kommt
    eine klare Meldung (DatenbankPasstNicht) statt eines kryptischen Fehlers beim Login.
    """
    from alembic import command

    leitung = leitung or engine
    einstellungen = alembic_einstellungen()
    with leitung.begin() as verbindung:
        einstellungen.attributes["verbindung"] = verbindung
        tabellen = set(inspect(verbindung).get_table_names())
        if tabellen and "alembic_version" not in tabellen:
            fehlt = fehlende_spalten(verbindung)
            if fehlt:
                raise DatenbankPasstNicht(", ".join(fehlt[:5]) + (" ..." if len(fehlt) > 5 else ""))
            command.stamp(einstellungen, "head")
        else:
            command.upgrade(einstellungen, "head")


# Alter Name, damit nichts kaputtgeht
tabellen_anlegen = datenbank_vorbereiten


MELDUNG_ALTE_DATENBANK = """
================================================================
  Die Datenbank-Datei ist von einer alten Version der App
  und passt nicht mehr (es fehlt: {fehlt}).

  Zum Testen einfach neu anlegen (die Testdaten gehen dabei verloren):

    1. Server mit Strg + C stoppen
    2. python -m app.zuruecksetzen
    3. python -m uvicorn app.main:app --reload
================================================================
"""


def hole_session():
    """Gibt eine 'Session' (ein Gespraech mit der DB) aus und schliesst sie danach wieder."""
    with Session(engine) as session:
        yield session


def datenbank_vorbereiten_oder_meldung() -> None:
    """Fuer Befehle im Terminal: bei alter Datenbank die Meldung zeigen statt Fehlertext."""
    try:
        datenbank_vorbereiten()
    except DatenbankPasstNicht as fehler:
        print(MELDUNG_ALTE_DATENBANK.format(fehlt=fehler))
        raise SystemExit(1)
