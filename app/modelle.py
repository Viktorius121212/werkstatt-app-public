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
    ABGELEHNT = "abgelehnt"          # Kunde hat den KVA abgelehnt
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
    einheit: str = "Stück"  # z. B. "Stueck", "Satz", "Liter"


# ---------------------------------------------------------------------------
# Baustein 2: Kostenvoranschlag (KVA)
# ---------------------------------------------------------------------------


class KVAStatus(str, Enum):
    ENTWURF = "entwurf"          # Meister kann noch alles aendern
    FREIGEGEBEN = "freigegeben"  # Meister ist fertig, wird nicht mehr veraendert


class KundenEntscheidung(str, Enum):
    """Was der Kunde ueber den Kundenlink geantwortet hat (Baustein 4)."""

    ANGENOMMEN = "angenommen"
    ABGELEHNT = "abgelehnt"


class Kostenvoranschlag(SQLModel, table=True):
    """Der KVA zu einem Auftrag. Die einzelnen Zeilen stehen in KVAPosition."""

    id: Optional[int] = Field(default=None, primary_key=True)
    werkstatt_id: int = Field(foreign_key="werkstatt.id", index=True)
    auftrag_id: int = Field(foreign_key="auftrag.id", index=True)
    status: KVAStatus = KVAStatus.ENTWURF
    mwst_prozent: int = 19   # Mehrwertsteuersatz in Prozent
    quelle: str = "ki"       # "ki" oder "ohne_ki" (Stichwortsuche als Ersatz)
    erstellt_am: datetime = Field(default_factory=jetzt)

    # --- Baustein 4: Kundenlink ---
    # Geheimer, zufaelliger Teil des Links (/k/<token>). Wer ihn kennt, sieht den KVA.
    kunden_token: Optional[str] = Field(default=None, index=True, unique=True)
    kunde_entscheidung: Optional[KundenEntscheidung] = None  # leer = noch keine Antwort
    kunde_entschieden_am: Optional[datetime] = None
    kunde_nachricht: Optional[str] = None  # optionaler Text vom Kunden
    telefonisch: bool = False  # True = Meister hat die Antwort eingetragen (Telefon)
    email_gesendet_am: Optional[datetime] = None


class KVAPosition(SQLModel, table=True):
    """Eine Zeile im KVA, z. B. '1 Satz Bremsbelaege vorne' oder '1,5 Std Arbeitszeit'."""

    id: Optional[int] = Field(default=None, primary_key=True)
    werkstatt_id: int = Field(foreign_key="werkstatt.id", index=True)
    kva_id: int = Field(foreign_key="kostenvoranschlag.id", index=True)
    art: Positionsart = Positionsart.TEIL
    bezeichnung: str
    menge: float = 1           # Stueckzahl, Liter oder Stunden (bei Arbeit)
    einheit: str = "Stück"
    einzelpreis_cent: int      # netto, pro Einheit
    preisposition_id: Optional[int] = Field(default=None, foreign_key="preisposition.id")
