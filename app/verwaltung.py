"""
Verwaltung im Terminal: neue Werkstatt anlegen, Nutzer anlegen, Passwort aendern.

Bild dazu: Das ist der Hintereingang fuer DICH als Anbieter. Die Werkstaetten
melden sich nur vorne an (Login-Seite), anlegen tust du sie hier.

Lokal (PowerShell im Projektordner):
    python -m app.verwaltung werkstatt     neue Werkstatt + ersten Nutzer anlegen
    python -m app.verwaltung nutzer        weiteren Nutzer fuer eine Werkstatt anlegen
    python -m app.verwaltung passwort      Passwort eines Nutzers neu setzen
    python -m app.verwaltung liste         alle Werkstaetten und Nutzer anzeigen
    python -m app.verwaltung rolle         Nutzer zum Chef oder Mitarbeiter machen
    python -m app.verwaltung betreiber     dich als Betreiber eintragen (Fehlerprotokoll sehen)

Auf dem Server dasselbe mit "docker compose exec app" davor, z. B.:
    docker compose exec app python -m app.verwaltung werkstatt
"""

import sys
from getpass import getpass

from sqlmodel import Session, select

from app.datenbank import datenbank_vorbereiten_oder_meldung, engine
from app.modelle import Nutzer, Werkstatt
from app.sicherheit import passwort_hashen

MINDESTLAENGE = 8


def frage(text: str) -> str:
    antwort = ""
    while not antwort:
        antwort = input(text).strip()
    return antwort


def frage_passwort() -> str:
    while True:
        passwort = getpass(f"Passwort (mind. {MINDESTLAENGE} Zeichen, wird nicht angezeigt): ")
        if len(passwort) < MINDESTLAENGE:
            print("Zu kurz.")
            continue
        if getpass("Passwort wiederholen: ") != passwort:
            print("Die beiden Eingaben sind verschieden.")
            continue
        return passwort


def nutzer_anlegen(session: Session, werkstatt_id: int, email: str, passwort: str,
                   name: str = "", rolle: str = "mitarbeiter") -> Nutzer:
    email = email.strip().lower()
    if session.exec(select(Nutzer).where(Nutzer.email == email)).first():
        raise ValueError(f"Es gibt schon einen Nutzer mit {email}")
    nutzer = Nutzer(werkstatt_id=werkstatt_id, email=email, name=name, rolle=rolle,
                    passwort_hash=passwort_hashen(passwort))
    session.add(nutzer)
    session.commit()
    return nutzer


def befehl_werkstatt(session: Session) -> None:
    name = frage("Name der Werkstatt: ")
    email = frage("E-Mail der Werkstatt (Antworten von Kunden gehen dahin): ")
    werkstatt = Werkstatt(name=name, email=email)
    session.add(werkstatt)
    session.commit()
    session.refresh(werkstatt)
    print(f"Werkstatt angelegt (Nummer {werkstatt.id}). Jetzt der erste Nutzer:")
    login = frage("Login-E-Mail des Chefs: ")
    name = frage("Vorname des Chefs (steht als 'Es bediente Sie' auf dem KVA): ")
    nutzer_anlegen(session, werkstatt.id, login, frage_passwort(), name=name, rolle="chef")
    print("Fertig. Die restlichen Angaben (Adresse, Steuernummer ...) im Browser unter Einstellungen.")


def befehl_nutzer(session: Session) -> None:
    befehl_liste(session)
    werkstatt_id = int(frage("Nummer der Werkstatt: "))
    if session.get(Werkstatt, werkstatt_id) is None:
        print("Diese Werkstatt gibt es nicht.")
        return
    email = frage("Login-E-Mail: ")
    name = frage("Vorname (steht als 'Es bediente Sie' auf dem KVA): ")
    rolle = "chef" if frage("Chef? (j/n): ").lower().startswith("j") else "mitarbeiter"
    nutzer_anlegen(session, werkstatt_id, email, frage_passwort(), name=name, rolle=rolle)
    print(f"Nutzer angelegt ({rolle}).")


def befehl_passwort(session: Session) -> None:
    email = frage("Login-E-Mail: ").lower()
    nutzer = session.exec(select(Nutzer).where(Nutzer.email == email)).first()
    if nutzer is None:
        print("Diesen Nutzer gibt es nicht.")
        return
    nutzer.passwort_hash = passwort_hashen(frage_passwort())
    session.add(nutzer)
    session.commit()
    print("Passwort geaendert.")


def befehl_liste(session: Session) -> None:
    for w in session.exec(select(Werkstatt).order_by(Werkstatt.id)).all():
        print(f"[{w.id}] {w.name} <{w.email}>")
        for n in session.exec(select(Nutzer).where(Nutzer.werkstatt_id == w.id)).all():
            extra = [n.rolle] + (["Betreiber"] if n.betreiber else []) + ([] if n.aktiv else ["gesperrt"])
            print(f"      Nutzer: {n.email} ({n.name or '-'}, {', '.join(extra)})")


def befehl_rolle(session: Session) -> None:
    email = frage("Login-E-Mail: ").lower()
    nutzer = session.exec(select(Nutzer).where(Nutzer.email == email)).first()
    if nutzer is None:
        print("Diesen Nutzer gibt es nicht.")
        return
    nutzer.rolle = "chef" if frage("Chef? (j/n): ").lower().startswith("j") else "mitarbeiter"
    session.add(nutzer)
    session.commit()
    print(f"{nutzer.email} ist jetzt {nutzer.rolle}.")


def befehl_betreiber(session: Session) -> None:
    """Betreiber = du. Du siehst im Menue "Fehlerprotokoll" und tauchst nicht bei
    "Zustaendig" auf. Gibt es die E-Mail noch nicht, wird ein eigener Login angelegt."""
    email = frage("Deine Login-E-Mail als Betreiber: ").lower()
    nutzer = session.exec(select(Nutzer).where(Nutzer.email == email)).first()
    if nutzer is None:
        befehl_liste(session)
        werkstatt_id = int(frage("Neuer Login - in welcher Werkstatt (Nummer)? "))
        if session.get(Werkstatt, werkstatt_id) is None:
            print("Diese Werkstatt gibt es nicht.")
            return
        nutzer = nutzer_anlegen(session, werkstatt_id, email, frage_passwort(), name="Betreiber")
    nutzer.betreiber = True
    session.add(nutzer)
    session.commit()
    print(f"{nutzer.email} ist jetzt Betreiber. Fehlerprotokoll: /betreiber/fehler")


BEFEHLE = {"werkstatt": befehl_werkstatt, "nutzer": befehl_nutzer,
           "passwort": befehl_passwort, "liste": befehl_liste,
           "rolle": befehl_rolle, "betreiber": befehl_betreiber}


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1] not in BEFEHLE:
        print(__doc__)
        return
    datenbank_vorbereiten_oder_meldung()
    with Session(engine) as session:
        BEFEHLE[sys.argv[1]](session)


if __name__ == "__main__":
    main()
