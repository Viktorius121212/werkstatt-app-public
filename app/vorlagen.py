"""
Die Schablonen (Templates) fuer alle HTML-Seiten und ihre kleinen Helfer.

Liegt in einer eigenen Datei, weil Meister-Seiten UND Kundenseite sie brauchen.
"""

from pathlib import Path

from fastapi.templating import Jinja2Templates

from app.kundenlink import ortszeit
from app.kva import zeilensumme_cent

# Ordner mit den Schablonen (app/templates)
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")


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
    "kva_erstellt": "KVA erstellt",
    "freigegeben": "Vom Kunden freigegeben",
    "abgelehnt": "Vom Kunden abgelehnt",
    "erledigt": "Erledigt",
    "abgerechnet": "Abgerechnet",
}
templates.env.globals["STATUS_TEXT"] = STATUS_TEXT


def euro_zu_cent(text: str) -> int:
    """Eingabe aus einem Formular in Cent umwandeln: '95' -> 9500, '12,50' -> 1250.

    Auch '1.234,50' (mit Tausenderpunkt) klappt. Unsinn -> ValueError.
    """
    text = text.strip().replace("€", "").replace(" ", "")
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    return round(float(text) * 100)
