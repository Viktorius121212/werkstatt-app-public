"""
Startpunkt der Web-App.

Starten mit:   python -m uvicorn app.main:app --reload
Dann im Browser:  http://127.0.0.1:8000  (fuehrt zur Anmeldung)
Meister-Oberflaeche:  http://127.0.0.1:8000/meister
Automatische API-Doku:  http://127.0.0.1:8000/docs
"""

import os
import traceback
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import fehlerprotokoll

from app.anmeldung import NichtAngemeldet, aktuelle_werkstatt
from app.anmeldung import router as anmeldung_router
from app.datenbank import (MELDUNG_ALTE_DATENBANK, DatenbankPasstNicht, datenbank_vorbereiten,
                           hole_session)
from app.modelle import Werkstatt
from app.routen_betreiber import router as betreiber_router
from app.routen_kunde import router as kunde_router
from app.routen_kva import router as kva_router
from app.routen_oberflaeche import router as oberflaeche_router
from app.routen_rechnung import router as rechnung_router
from app.routen_verwaltung import router as verwaltung_router
from app.vorlagen import templates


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
app.include_router(betreiber_router)  # nur fuer dich: /betreiber/fehler
# Feste Dateien (CSS, JavaScript) aus dem Ordner app/static unter /static anbieten
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")


@app.exception_handler(NichtAngemeldet)
def nicht_angemeldet(request: Request, fehler: NichtAngemeldet):
    """Ohne Login: Webseiten leiten zur Anmeldung, die API antwortet mit 401."""
    if request.url.path.startswith("/meister"):
        ziel = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(f"/login?weiter={quote(ziel)}", status_code=303)
    return JSONResponse({"detail": "Bitte anmelden"}, status_code=401)


# --- Fehler freundlich anzeigen -------------------------------------------------------
# Werkstatt und Kunden sollen nie technische Fehlermeldungen sehen (z. B. JSON oder
# "Internal Server Error"). Webseiten bekommen eine nette Seite, die API kurzen Text.

def ist_webseite(request: Request) -> bool:
    """Webseite (Browser zeigt HTML) oder API (JavaScript holt JSON)?"""
    pfad = request.url.path
    return (pfad.startswith(("/meister", "/k/", "/betreiber", "/login"))
            and not pfad.endswith(("/zustand", "/anwesend", "/verlassen", "/senden")))


def fehlerseite(request: Request, text: str, status: int):
    zurueck = "/meister" if request.url.path.startswith("/meister") else ""
    return templates.TemplateResponse(request, "fehler.html", {"text": text, "zurueck": zurueck},
                                      status_code=status)


@app.exception_handler(StarletteHTTPException)
def http_fehler(request: Request, fehler: StarletteHTTPException):
    """Erwartete Fehler (z. B. 'Auftrag nicht gefunden'): Text ist schon fuer Menschen gedacht."""
    if ist_webseite(request):
        text = fehler.detail if fehler.status_code < 500 else "Da ist etwas schiefgelaufen."
        if fehler.status_code == 404 and text == "Not Found":
            text = "Diese Seite gibt es nicht."
        return fehlerseite(request, text, fehler.status_code)
    return JSONResponse({"detail": fehler.detail}, status_code=fehler.status_code,
                        headers=getattr(fehler, "headers", None))


@app.exception_handler(RequestValidationError)
def eingabe_fehler(request: Request, fehler: RequestValidationError):
    """Formular unvollstaendig oder Unsinn eingegeben."""
    if ist_webseite(request):
        return fehlerseite(request, "Bitte die Eingaben prüfen: Es fehlt etwas oder ein Wert "
                                    "passt nicht.", 400)
    return JSONResponse({"detail": "Eingabe ungültig", "fehler": fehler.errors()}, status_code=422)


@app.exception_handler(Exception)
def unerwarteter_fehler(request: Request, fehler: Exception):
    """Programmfehler: ins Fehlerprotokoll schreiben, dem Nutzer nur eine freundliche Seite zeigen."""
    session = getattr(request.state, "db", None)
    erzeuger = None
    if session is None:
        erzeuger = app.dependency_overrides.get(hole_session, hole_session)()
        session = next(erzeuger)
    try:
        session.rollback()
        nutzer = getattr(request.state, "nutzer", None)
        fehlerprotokoll.melden(
            session, f"{request.method} {request.url.path}", repr(fehler),
            "".join(traceback.format_exception(fehler)),
            werkstatt_id=getattr(request.state, "werkstatt_id", None),
            nutzer_id=nutzer.id if nutzer is not None else None)
    finally:
        if erzeuger is not None:
            erzeuger.close()
    if ist_webseite(request):
        return fehlerseite(request, "Da ist leider etwas schiefgelaufen. Bitte noch einmal "
                                    "versuchen. Der Fehler wurde gemeldet.", 500)
    return JSONResponse({"detail": "Da ist etwas schiefgelaufen. Bitte noch einmal versuchen."},
                        status_code=500)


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
