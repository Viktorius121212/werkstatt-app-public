"""
Verbindung zur Datenbank.

Zum Testen nehmen wir SQLite: Die ganze Datenbank ist EINE Datei
(werkstatt.db) im Projektordner. Kein Server, nichts zu installieren.
Auf dem Server setzen wir DATENBANK_URL auf PostgreSQL (siehe docker-compose.yml).
"""

import os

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


def tabellen_anlegen() -> None:
    """Legt alle Tabellen aus modelle.py an (falls sie noch nicht existieren)."""
    from app import modelle  # noqa: F401  (Import sorgt dafuer, dass alle Tabellen bekannt sind)

    SQLModel.metadata.create_all(engine)


def hole_session():
    """Gibt eine 'Session' (ein Gespraech mit der DB) aus und schliesst sie danach wieder."""
    with Session(engine) as session:
        yield session
