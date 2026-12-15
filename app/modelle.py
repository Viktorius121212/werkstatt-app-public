"""
Datenmodelle = die Tabellen unserer Datenbank.

Jede Klasse mit "table=True" wird zu einer Tabelle.
Jedes Feld (z. B. name: str) wird zu einer Spalte.

Mandantenfaehig: Fast jede Tabelle hat eine Spalte "werkstatt_id".
So wissen wir bei jedem Kunden, Auto und Auftrag, zu welcher Werkstatt
er gehoert, und Werkstatt A sieht nie die Daten von Werkstatt B.

Geld speichern wir in CENT als ganze Zahl (int), z. B. 12,50 EUR = 1250.
Grund: Kommazahlen (float) haben winzige Rundungsfehler, ganze Zahlen nicht.
"""

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from sqlmodel import Field, SQLModel


def jetzt() -> datetime:
    """Aktuelle Uhrzeit (UTC). Wird als Standardwert fuer 'erstellt_am' benutzt."""
    return datetime.now(timezone.utc)


class Werkstatt(SQLModel, table=True):
    """Eine Werkstatt = ein Kunde von uns (ein 'Mandant')."""

    id: Optional[int] = Field(default=None, primary_key=True)  # vergibt die DB selbst
    name: str
    email: str
    stundensatz_cent: int = 9500  # Arbeitsstunde netto, Standard 95,00 EUR
    erstellt_am: datetime = Field(default_factory=jetzt)


class Kunde(SQLModel, table=True):
    """Ein Kunde der Werkstatt (Autobesitzer)."""

    id: Optional[int] = Field(default=None, primary_key=True)
    werkstatt_id: int = Field(foreign_key="werkstatt.id", index=True)
    name: str
    email: Optional[str] = None
    telefon: Optional[str] = None


class Fahrzeug(SQLModel, table=True):
    """Ein Auto oder Motorrad, das einem Kunden gehoert."""

    id: Optional[int] = Field(default=None, primary_key=True)
    werkstatt_id: int = Field(foreign_key="werkstatt.id", index=True)
    kunde_id: int = Field(foreign_key="kunde.id")
    kennzeichen: str
    marke: str
    modell: str
    fin: Optional[str] = None  # Fahrgestellnummer, nicht immer bekannt
    km_stand: Optional[int] = None # Kilometerstand des Fahrzeugs


class Auftragsstatus(str, Enum):
    """Die Stationen, die ein Auftrag durchlaeuft."""

    OFFEN = "offen"                  # Auto ist da, noch kein Befund
    KVA_ERSTELLT = "kva_erstellt"    # Kostenvoranschlag ist fertig
    FREIGEGEBEN = "freigegeben"      # Kunde hat zugestimmt
    ERLEDIGT = "erledigt"            # Arbeit ist gemacht
    ABGERECHNET = "abgerechnet"      # Rechnung ist raus


class Auftrag(SQLModel, table=True):
    """Ein Werkstattauftrag: Welches Fahrzeug, was ist kaputt, wie ist der Stand."""

    id: Optional[int] = Field(default=None, primary_key=True)
    werkstatt_id: int = Field(foreign_key="werkstatt.id", index=True)
    fahrzeug_id: int = Field(foreign_key="fahrzeug.id")
    befund: str = ""  # Text vom Mechaniker (spaeter per Handy-Diktat)
    status: Auftragsstatus = Auftragsstatus.OFFEN
    erstellt_am: datetime = Field(default_factory=jetzt)


class Positionsart(str, Enum):
    TEIL = "teil"      # z. B. Bremsbelaege
    ARBEIT = "arbeit"  # z. B. Pauschale "Oelwechsel"


class Preisposition(SQLModel, table=True):
    """Eine Zeile aus der Preisliste der Werkstatt. Daraus waehlt spaeter die KI."""

    id: Optional[int] = Field(default=None, primary_key=True)
    werkstatt_id: int = Field(foreign_key="werkstatt.id", index=True)
    bezeichnung: str
    art: Positionsart = Positionsart.TEIL
    preis_cent: int  # netto, pro Einheit
    einheit: str = "Stueck"  # z. B. "Stueck", "Satz", "Liter"
