"""
Die Schablonen (Templates) fuer alle HTML-Seiten und ihre kleinen Helfer.

Liegt in einer eigenen Datei, weil Meister-Seiten UND Kundenseite sie brauchen.
"""

from pathlib import Path

from fastapi.templating import Jinja2Templates
from sqlmodel import select

from app.kundenlink import ortszeit
from app.kva import zeilensumme_cent

def neue_antworten(request) -> dict:
    """Gibt jeder Meister-Seite die Zahl der ungelesenen Kundenantworten mit.

    So kann oben im Menue "1 neue Kundenantwort" stehen. Die Werkstatt hat
    anmeldung.py vorher in request.state abgelegt (auf der Kundenseite nicht).
    """
    werkstatt_id = getattr(request.state, "werkstatt_id", None)
    if werkstatt_id is None:
        return {"neue_antworten": 0}
    from app.modelle import Kostenvoranschlag  # hier, damit es keinen Import-Kreis gibt

    anzahl = len(request.state.db.exec(
        select(Kostenvoranschlag.id).where(Kostenvoranschlag.werkstatt_id == werkstatt_id,
                                           Kostenvoranschlag.antwort_ungelesen == True)  # noqa: E712
    ).all())
    return {"neue_antworten": anzahl}


def angemeldet(request) -> dict:
    """Name des angemeldeten Nutzers fuer das Menue ("👤 Hans"), sonst leer.
    Dazu: Ist er Chef? Betreiber? Welches Aussehen hat er gewaehlt?"""
    nutzer = getattr(request.state, "nutzer", None)
    return {
        "angemeldet": getattr(request.state, "angemeldet", ""),
        "ist_chef": nutzer is not None and nutzer.rolle == "chef",
        "ist_betreiber": nutzer is not None and nutzer.betreiber,
        "darf_rechnungen": nutzer is not None and (nutzer.rolle == "chef" or nutzer.darf_rechnungen),
        "aussehen": nutzer.aussehen if nutzer is not None else "werkhalle",
    }


# Ordner mit den Schablonen (app/templates)
templates = Jinja2Templates(directory=Path(__file__).parent / "templates",
                            context_processors=[neue_antworten, angemeldet])


def euro_ohne_zeichen(cent: int) -> str:
    """5550 -> '55,50'  (deutsche Schreibweise mit Komma, fuer Eingabefelder)"""
    return f"{cent / 100:.2f}".replace(".", ",")


def euro(cent: int) -> str:
    """5550 -> '55,50 €'"""
    return euro_ohne_zeichen(cent) + " €"


def menge_text(menge: float) -> str:
    """1.0 -> '1', 1.5 -> '1,5'"""
    if menge == int(menge):
        return str(int(menge))
    return f"{menge:g}".replace(".", ",")


# Filter kann man in der Schablone so benutzen:  {{ betrag | euro }}
templates.env.filters["euro"] = euro
templates.env.filters["euro_ohne_zeichen"] = euro_ohne_zeichen
templates.env.filters["menge"] = menge_text
templates.env.filters["ortszeit"] = ortszeit
# Funktion, die man in der Schablone aufrufen kann:  {{ zeilensumme(p) }}
templates.env.globals["zeilensumme"] = zeilensumme_cent

# Status auf Deutsch fuer die Anzeige
STATUS_TEXT = {
    "offen": "Offen",
    "kva_erstellt": "KVA in Arbeit",
    "gesendet": "Beim Kunden, wartet",
    "freigegeben": "Vom Kunden freigegeben",
    "abgelehnt": "Vom Kunden abgelehnt",
    "erledigt": "Erledigt",
    "abgerechnet": "Abgerechnet",
    "storniert": "Storniert",
}
templates.env.globals["STATUS_TEXT"] = STATUS_TEXT

from app.kennzeichen import LAENDER  # noqa: E402  (Laenderliste fuer das Kennzeichen)
templates.env.globals["LAENDER"] = LAENDER

from app.protokoll import WEGE  # noqa: E402  ("per WhatsApp", "per E-Mail" ...)
templates.env.globals["WEGE"] = WEGE


def euro_zu_cent(text: str) -> int:
    """Eingabe aus einem Formular in Cent umwandeln: '95' -> 9500, '12,50' -> 1250.

    Auch '1.234,50' (mit Tausenderpunkt) klappt. Unsinn -> ValueError.
    """
    text = text.strip().replace("€", "").replace(" ", "")
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    return round(float(text) * 100)
