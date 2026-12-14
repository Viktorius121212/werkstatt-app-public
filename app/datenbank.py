"""
Verbindung zur Datenbank.

Zum Testen nehmen wir SQLite: Die ganze Datenbank ist EINE Datei
(werkstatt.db) im Projektordner. Kein Server, nichts zu installieren.
Spaeter auf dem Server tauschen wir nur DATENBANK_URL gegen PostgreSQL aus.
"""

import os

from sqlmodel import Session, SQLModel, create_engine

# Adresse der Datenbank. Kann ueber eine Umgebungsvariable geaendert werden,
# sonst wird die Datei "werkstatt.db" benutzt.
DATENBANK_URL = os.getenv("DATENBANK_URL", "sqlite:///werkstatt.db")

# Die "engine" ist die Leitung zur Datenbank.
# check_same_thread=False braucht SQLite, weil FastAPI mehrere Threads nutzt.
engine = create_engine(DATENBANK_URL, connect_args={"check_same_thread": False})


def tabellen_anlegen() -> None:
    """Legt alle Tabellen aus modelle.py an (falls sie noch nicht existieren)."""
    from app import modelle  # noqa: F401  (Import sorgt dafuer, dass alle Tabellen bekannt sind)

    SQLModel.metadata.create_all(engine)


def hole_session():
    """Gibt eine 'Session' (ein Gespraech mit der DB) aus und schliesst sie danach wieder."""
    with Session(engine) as session:
        yield session
