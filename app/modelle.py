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

from datetime import date, datetime, timezone
from enum import Enum
from typing import Optional

from sqlalchemy import Column, LargeBinary, UniqueConstraint
from sqlmodel import Field, SQLModel


def jetzt() -> datetime:
    """Aktuelle Uhrzeit (UTC). Wird als Standardwert fuer 'erstellt_am' benutzt."""
    return datetime.now(timezone.utc)


STANDARD_KVA_HINWEIS = ("Eventuelle, erst nach Demontage sichtbare Schäden sind nicht "
                        "Bestandteil dieses Kostenvoranschlags.")
STANDARD_AGB_HINWEIS = ("Ein eventueller Auftrag wird zu unseren allgemeinen "
                        "Geschäftsbedingungen erteilt.")
STANDARD_RECHNUNG_HINWEIS = "Vielen Dank für Ihren Auftrag! Wir wünschen allzeit gute Fahrt."


class Werkstatt(SQLModel, table=True):
    """Eine Werkstatt = ein Kunde von uns (ein 'Mandant')."""

    id: Optional[int] = Field(default=None, primary_key=True)  # vergibt die DB selbst
    name: str
    email: str
    stundensatz_cent: int = 9500  # Arbeitsstunde netto, Standard 95,00 EUR
    erstellt_am: datetime = Field(default_factory=jetzt)

    # --- Baustein 5: Stammdaten fuer die Rechnung (Pflichtangaben § 14 UStG) ---
    inhaber: Optional[str] = None       # z. B. "Inh. Hans Meier"
    strasse: Optional[str] = None
    plz: Optional[str] = None
    ort: Optional[str] = None
    telefon: Optional[str] = None
    steuernummer: Optional[str] = None  # vom Finanzamt ...
    ust_id: Optional[str] = None        # ... oder USt-IdNr. (eins von beiden ist Pflicht)
    iban: Optional[str] = None
    bic: Optional[str] = None
    bank: Optional[str] = None
    zahlungsziel_tage: int = 14
    # Die Nummer, die die NAECHSTE Rechnung bekommt (lueckenlos hochzaehlen)
    naechste_rechnungsnummer: int = 1

    # --- Arbeitswerte (AW): viele Werkstaetten rechnen nicht in Stunden, sondern in AW ---
    aw_preis_cent: int = 0           # Preis pro AW netto, z. B. 1582 = 15,82 EUR (0 = AW nicht benutzt)
    aw_pro_stunde: int = 12          # 12 AW = 1 Stunde (1 AW = 5 Minuten)
    arbeitseinheit: str = "Std"      # "Std" oder "AW": so schlaegt der KVA die Arbeitszeit vor

    # --- Standardtexte unten auf KVA und Rechnung ---
    kva_gueltig_tage: int = 14
    kva_hinweis: str = STANDARD_KVA_HINWEIS
    agb_hinweis: str = STANDARD_AGB_HINWEIS
    rechnung_hinweis: str = STANDARD_RECHNUNG_HINWEIS


class Kunde(SQLModel, table=True):
    """Ein Kunde der Werkstatt (Autobesitzer)."""

    id: Optional[int] = Field(default=None, primary_key=True)
    werkstatt_id: int = Field(foreign_key="werkstatt.id", index=True)
    name: str
    email: Optional[str] = None
    telefon: Optional[str] = None
    strasse: Optional[str] = None  # Adresse brauchen wir fuer die Rechnung
    plz: Optional[str] = None
    ort: Optional[str] = None


class Fahrzeug(SQLModel, table=True):
    """Ein Auto oder Motorrad, das einem Kunden gehoert."""

    id: Optional[int] = Field(default=None, primary_key=True)
    werkstatt_id: int = Field(foreign_key="werkstatt.id", index=True)
    kunde_id: int = Field(foreign_key="kunde.id")
    kennzeichen: str
    land: str = "D"  # Nationalitaetszeichen des Kennzeichens (D, A, CH, NL ...)
    marke: str
    modell: str
    fin: Optional[str] = None  # Fahrgestellnummer, nicht immer bekannt
    km_stand: Optional[int] = None  # Kilometerstand des Fahrzeugs
    erstzulassung: Optional[date] = None


class Auftragsstatus(str, Enum):
    """Die Stationen, die ein Auftrag durchlaeuft."""

    OFFEN = "offen"                  # Auto ist da, noch kein Befund
    KVA_ERSTELLT = "kva_erstellt"    # Kostenvoranschlag ist in Arbeit (Entwurf)
    GESENDET = "gesendet"            # KVA ist beim Kunden, wartet auf Antwort
    FREIGEGEBEN = "freigegeben"      # Kunde hat zugestimmt
    ABGELEHNT = "abgelehnt"          # Kunde hat den KVA abgelehnt
    ERLEDIGT = "erledigt"            # Arbeit ist gemacht
    ABGERECHNET = "abgerechnet"      # Rechnung ist raus
    STORNIERT = "storniert"          # Auftrag abgebrochen (z. B. Kunde holt Auto ab)


class Auftrag(SQLModel, table=True):
    """Ein Werkstattauftrag: Welches Fahrzeug, was ist kaputt, wie ist der Stand."""

    id: Optional[int] = Field(default=None, primary_key=True)
    werkstatt_id: int = Field(foreign_key="werkstatt.id", index=True)
    fahrzeug_id: int = Field(foreign_key="fahrzeug.id")
    befund: str = ""  # Text vom Mechaniker (spaeter per Handy-Diktat)
    status: Auftragsstatus = Auftragsstatus.OFFEN
    erstellt_am: datetime = Field(default_factory=jetzt)
    # Wer kuemmert sich um den Auftrag? (z. B. Tom Motorraeder, Hans Autos)
    zustaendig_id: Optional[int] = Field(default=None, foreign_key="nutzer.id", index=True)
    # Wer erstellt GERADE einen KVA (die KI denkt nach)? Damit nicht zwei gleichzeitig klicken.
    kva_in_arbeit_von_id: Optional[int] = Field(default=None, foreign_key="nutzer.id")
    kva_in_arbeit_seit: Optional[datetime] = None
    # Papierkorb: gesetzt = geloescht (30 Tage wiederherstellbar, danach ganz weg)
    geloescht_am: Optional[datetime] = None
    geloescht_von_id: Optional[int] = None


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
    einheit: str = "Stück"  # z. B. "Stück", "Satz", "Liter"
    artikelnummer: Optional[str] = None  # z. B. Teilenummer vom Hersteller
    # Statt Loeschen auf "inaktiv" setzen: alte KVAs verweisen evtl. noch darauf
    aktiv: bool = True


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
    # True = Kunde hat geantwortet, Meister hat den KVA seitdem noch nicht angeschaut
    antwort_ungelesen: bool = False

    # --- Ueberarbeiten: Version 2, 3 ... eines KVA ---
    version: int = 1
    vorgaenger_id: Optional[int] = Field(default=None, foreign_key="kostenvoranschlag.id")
    # Gesetzt, wenn es eine neuere Version gibt -> der alte Kundenlink gilt nicht mehr
    ersetzt_durch_id: Optional[int] = None

    # --- Zwei Leute gleichzeitig ---
    # Zaehlt bei JEDER Aenderung um 1 hoch. Der Browser schickt mit, welchen Stand er kennt.
    # Passt der nicht mehr, hat jemand anders inzwischen geaendert -> Meldung statt still ueberschreiben.
    stand: int = 0
    geaendert_von_id: Optional[int] = Field(default=None, foreign_key="nutzer.id")

    # Papierkorb (nur Entwuerfe): gesetzt = geloescht, 30 Tage wiederherstellbar
    geloescht_am: Optional[datetime] = None
    geloescht_von_id: Optional[int] = None

    # Wie und wann wurde der KVA an den Kunden geschickt? (whatsapp, email, qr, link)
    gesendet_am: Optional[datetime] = None
    gesendet_weg: Optional[str] = None
    gesendet_von_id: Optional[int] = None
    # Wann hat der Kunde den Link zum ersten Mal geoeffnet?
    kunde_geoeffnet_am: Optional[datetime] = None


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
    artikelnummer: Optional[str] = None
    # True = steht nicht in der Preisliste, der Meister muss den Preis noch eintragen
    preis_fehlt: bool = False


# ---------------------------------------------------------------------------
# Baustein 5: Rechnung
# ---------------------------------------------------------------------------


class Rechnung(SQLModel, table=True):
    """Eine fertige Rechnung. Wird NIE mehr geaendert.

    Das PDF wird beim Erstellen einmal gebaut und hier gespeichert.
    Aendert die Werkstatt spaeter ihre Adresse, bleibt die alte Rechnung,
    wie sie war (so verlangt es auch das Finanzamt).
    """

    # Jede Rechnungsnummer gibt es pro Werkstatt nur einmal
    __table_args__ = (UniqueConstraint("werkstatt_id", "nummer"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    werkstatt_id: int = Field(foreign_key="werkstatt.id", index=True)
    auftrag_id: int = Field(foreign_key="auftrag.id", index=True)
    kva_id: int = Field(foreign_key="kostenvoranschlag.id", unique=True)  # 1 Rechnung pro KVA
    nummer: int                     # 1, 2, 3 ... (lueckenlos pro Werkstatt)
    rechnungsnummer: str            # so steht sie auf dem Papier, z. B. "RE-00001"
    rechnungsdatum: date
    leistungsdatum: date            # wann die Arbeit gemacht wurde
    kunde_name: str                 # zum schnellen Anzeigen in der Liste
    netto_cent: int
    mwst_prozent: int
    mwst_cent: int
    brutto_cent: int
    pdf: bytes = Field(sa_column=Column(LargeBinary, nullable=False))
    erstellt_am: datetime = Field(default_factory=jetzt)


# ---------------------------------------------------------------------------
# Baustein 6: Login
# ---------------------------------------------------------------------------


class Nutzer(SQLModel, table=True):
    """Jemand aus einer Werkstatt, der sich anmelden darf (z. B. der Meister)."""

    id: Optional[int] = Field(default=None, primary_key=True)
    werkstatt_id: int = Field(foreign_key="werkstatt.id", index=True)
    email: str = Field(index=True, unique=True)  # damit meldet man sich an
    name: str = ""
    # NIE das Passwort selbst speichern, nur einen "Fingerabdruck" (Hash), siehe sicherheit.py
    passwort_hash: str
    aktiv: bool = True
    # "chef" darf Preisliste und Einstellungen aendern, "mitarbeiter" nur ansehen
    rolle: str = "mitarbeiter"
    # Betreiber = du als Anbieter der App: sieht die Fehlerliste, taucht nicht bei "Zustaendig" auf
    betreiber: bool = False
    # Aussehen der App fuer diesen Nutzer: "werkhalle" (hell) oder "carbon" (dunkel)
    aussehen: str = "werkhalle"
    # Darf dieser Mitarbeiter Rechnungen erstellen? (Der Chef darf es immer.)
    darf_rechnungen: bool = False
    erstellt_am: datetime = Field(default_factory=jetzt)


class Sitzung(SQLModel, table=True):
    """Ein Anmelde-Ausweis. Der Browser bekommt ein Cookie mit einem zufaelligen Text,
    wir speichern davon nur den Hash. Abmelden = Sitzung loeschen."""

    id: Optional[int] = Field(default=None, primary_key=True)
    token_hash: str = Field(index=True, unique=True)
    nutzer_id: int = Field(foreign_key="nutzer.id", index=True)
    gueltig_bis: datetime
    erstellt_am: datetime = Field(default_factory=jetzt)


class AuftragAnwesenheit(SQLModel, table=True):
    """Wer hat welche Auftragsseite gerade offen? Gleiches Prinzip wie bei KVAAnwesenheit."""

    __table_args__ = (UniqueConstraint("auftrag_id", "nutzer_id"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    auftrag_id: int = Field(foreign_key="auftrag.id", index=True)
    nutzer_id: int = Field(foreign_key="nutzer.id")
    zuletzt: datetime = Field(default_factory=jetzt)


class KVAAnwesenheit(SQLModel, table=True):
    """Wer hat welchen KVA gerade offen? Der Browser meldet sich alle 15 Sekunden.

    Damit kann die Seite anzeigen: "Tom bearbeitet diesen KVA gerade".
    """

    __table_args__ = (UniqueConstraint("kva_id", "nutzer_id"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    kva_id: int = Field(foreign_key="kostenvoranschlag.id", index=True)
    nutzer_id: int = Field(foreign_key="nutzer.id")
    zuletzt: datetime = Field(default_factory=jetzt)


class Fehlerbericht(SQLModel, table=True):
    """Ein technischer Fehler (KI nicht erreichbar, E-Mail kaputt, Programmfehler ...).

    Werkstatt und Kunden sehen davon nur eine freundliche Meldung. Hier steht das
    Technische, damit der Betreiber es unter /betreiber/fehler nachlesen kann.
    """

    id: Optional[int] = Field(default=None, primary_key=True)
    zeit: datetime = Field(default_factory=jetzt, index=True)
    ort: str                          # z. B. "KI", "E-Mail", "GET /meister/kva/3"
    meldung: str                      # kurz, eine Zeile
    details: str = ""                 # z. B. der Traceback
    werkstatt_id: Optional[int] = None
    nutzer_id: Optional[int] = None


class KVAProtokoll(SQLModel, table=True):
    """Nachweis: Was ist mit dem KVA passiert? (gesendet, vom Kunden geoeffnet, freigegeben ...)

    Bild dazu: das Fahrtenbuch des Kostenvoranschlags. Es wird nur hineingeschrieben,
    nie etwas geaendert oder geloescht.
    """

    id: Optional[int] = Field(default=None, primary_key=True)
    kva_id: int = Field(foreign_key="kostenvoranschlag.id", index=True)
    zeit: datetime = Field(default_factory=jetzt)
    was: str                      # z. B. "Per WhatsApp gesendet", "Vom Kunden freigegeben"
    wer: Optional[str] = None     # Name des Mitarbeiters oder "Kunde"
    details: Optional[str] = None  # z. B. Geraet/Browser des Kunden, Version des KVA
