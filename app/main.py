"""
Startpunkt der Web-App.

Starten mit:   python -m uvicorn app.main:app --reload
Dann im Browser:  http://127.0.0.1:8000
Automatische API-Doku:  http://127.0.0.1:8000/docs
"""

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from sqlmodel import Session, select

from app.datenbank import hole_session, tabellen_anlegen
from app.modelle import Werkstatt
from app.routen_kva import router as kva_router


@asynccontextmanager
async def beim_start(app: FastAPI):
    # Alles vor "yield" passiert einmal beim Starten der App.
    tabellen_anlegen()
    yield
    # Alles nach "yield" passiert beim Beenden (brauchen wir noch nicht).


app = FastAPI(title="Werkstatt-App", lifespan=beim_start)
app.include_router(kva_router)  # Baustein 2: Kostenvoranschlag


@app.get("/")
def startseite():
    """Einfacher Lebenszeichen-Test: Laeuft die App?"""
    return {"nachricht": "Werkstatt-App laeuft"}


@app.get("/werkstaetten")
def werkstaetten_anzeigen(session: Session = Depends(hole_session)):
    """Zeigt alle Werkstaetten aus der Datenbank (zum Pruefen, ob die DB geht)."""
    return session.exec(select(Werkstatt)).all()
