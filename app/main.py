"""
Startpunkt der Web-App.

Starten mit:   python -m uvicorn app.main:app --reload
Dann im Browser:  http://127.0.0.1:8000  (fuehrt zur Anmeldung)
Meister-Oberflaeche:  http://127.0.0.1:8000/meister
Automatische API-Doku:  http://127.0.0.1:8000/docs
"""

import os
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.anmeldung import NichtAngemeldet, aktuelle_werkstatt
from app.anmeldung import router as anmeldung_router
from app.datenbank import MELDUNG_ALTE_DATENBANK, DatenbankPasstNicht, datenbank_vorbereiten
from app.modelle import Werkstatt
from app.routen_kunde import router as kunde_router
from app.routen_kva import router as kva_router
from app.routen_oberflaeche import router as oberflaeche_router
from app.routen_rechnung import router as rechnung_router
from app.routen_verwaltung import router as verwaltung_router


@asynccontextmanager
async def beim_start(app: FastAPI):
    # Alles vor "yield" passiert einmal beim Starten der App.
    try:
        datenbank_vorbereiten()  # Datenbank auf neuesten Stand bringen (Daten bleiben)
    except DatenbankPasstNicht as fehler:
        print(MELDUNG_ALTE_DATENBANK.format(fehlt=fehler), flush=True)
        os._exit(1)  # sofort beenden, ohne seitenlange Fehlermeldung darunter
    yield
    # Alles nach "yield" passiert beim Beenden (brauchen wir noch nicht).


app = FastAPI(title="Werkstatt-App", lifespan=beim_start)
app.include_router(anmeldung_router)  # Baustein 6: /login und /abmelden
app.include_router(kva_router)  # Baustein 2: Kostenvoranschlag
# Verwaltung zuerst, sonst haelt /meister/auftraege/{id} das Wort "neu" fuer eine Nummer
app.include_router(verwaltung_router)  # Baustein 5: neuer Auftrag, Preisliste, Einstellungen
app.include_router(oberflaeche_router)  # Baustein 3: Meister-Oberflaeche (/meister)
app.include_router(rechnung_router)  # Baustein 5: Rechnungen als PDF
app.include_router(kunde_router)  # Baustein 4: Kundenlink (/k/...), OHNE Login
# Feste Dateien (CSS, JavaScript) aus dem Ordner app/static unter /static anbieten
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")


@app.exception_handler(NichtAngemeldet)
def nicht_angemeldet(request: Request, fehler: NichtAngemeldet):
    """Ohne Login: Webseiten leiten zur Anmeldung, die API antwortet mit 401."""
    if request.url.path.startswith("/meister"):
        ziel = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(f"/login?weiter={quote(ziel)}", status_code=303)
    return JSONResponse({"detail": "Bitte anmelden"}, status_code=401)


@app.get("/", include_in_schema=False)
def startseite():
    """Wer die Adresse aufruft, landet in der Meister-Oberflaeche (bzw. beim Login)."""
    return RedirectResponse("/meister", status_code=303)


@app.get("/gesundheit")
def gesundheit():
    """Lebenszeichen-Test: Laeuft die App? (fuer Docker und zum Pruefen)"""
    return {"nachricht": "Werkstatt-App laeuft"}


@app.get("/werkstaetten")
def werkstaetten_anzeigen(werkstatt: Werkstatt = Depends(aktuelle_werkstatt)):
    """Zeigt die eigene Werkstatt (andere Werkstaetten sieht man nie)."""
    return [werkstatt]
