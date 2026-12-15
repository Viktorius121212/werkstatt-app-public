"""
Startpunkt der Web-App.

Starten mit:   python -m uvicorn app.main:app --reload
Dann im Browser:  http://127.0.0.1:8000
Meister-Oberflaeche:  http://127.0.0.1:8000/meister
Automatische API-Doku:  http://127.0.0.1:8000/docs
"""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session, select

from app.datenbank import hole_session, tabellen_anlegen
from app.modelle import Werkstatt
from app.routen_kunde import router as kunde_router
from app.routen_kva import router as kva_router
from app.routen_oberflaeche import router as oberflaeche_router
from app.routen_rechnung import router as rechnung_router
from app.routen_verwaltung import router as verwaltung_router


@asynccontextmanager
async def beim_start(app: FastAPI):
    # Alles vor "yield" passiert einmal beim Starten der App.
    tabellen_anlegen()
    yield
    # Alles nach "yield" passiert beim Beenden (brauchen wir noch nicht).


app = FastAPI(title="Werkstatt-App", lifespan=beim_start)
app.include_router(kva_router)  # Baustein 2: Kostenvoranschlag
# Verwaltung zuerst, sonst haelt /meister/auftraege/{id} das Wort "neu" fuer eine Nummer
app.include_router(verwaltung_router)  # Baustein 5: neuer Auftrag, Preisliste, Einstellungen
app.include_router(oberflaeche_router)  # Baustein 3: Meister-Oberflaeche (/meister)
app.include_router(rechnung_router)  # Baustein 5: Rechnungen als PDF
app.include_router(kunde_router)  # Baustein 4: Kundenlink (/k/...)
# Feste Dateien (CSS, JavaScript) aus dem Ordner app/static unter /static anbieten
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")


@app.get("/")
def startseite():
    """Einfacher Lebenszeichen-Test: Laeuft die App?"""
    return {"nachricht": "Werkstatt-App laeuft"}


@app.get("/werkstaetten")
def werkstaetten_anzeigen(session: Session = Depends(hole_session)):
    """Zeigt alle Werkstaetten aus der Datenbank (zum Pruefen, ob die DB geht)."""
    return session.exec(select(Werkstatt)).all()
