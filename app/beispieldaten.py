"""
Fuellt die Datenbank mit ein paar Beispieldaten zum Ausprobieren.

Starten mit:   python -m app.beispieldaten
"""

from sqlmodel import Session, select

from app.datenbank import engine, tabellen_anlegen
from app.modelle import Auftrag, Fahrzeug, Kunde, Positionsart, Preisposition, Werkstatt
from app.verwaltung import nutzer_anlegen

# Nur fuer den Test auf dem eigenen Laptop. Auf dem Server NICHT benutzen.
DEMO_EMAIL = "meister@musterwerkstatt.de"
DEMO_PASSWORT = "werkstatt123"


def beispieldaten_anlegen() -> None:
    tabellen_anlegen()
    with Session(engine) as session:
        # Nicht doppelt anlegen, wenn das Skript zweimal laeuft
        if session.exec(select(Werkstatt)).first():
            print("Es gibt schon Daten, ich mache nichts.")
            return

        werkstatt = Werkstatt(
            name="Musterwerkstatt", email="info@musterwerkstatt.de", inhaber="Inh. Hans Muster",
            strasse="Hauptstraße 1", plz="27777", ort="Ganderkesee", telefon="04222 12345",
            steuernummer="56/123/45678", iban="DE02 1203 0000 0000 2020 51", bank="Musterbank",
        )
        session.add(werkstatt)
        session.commit()        # jetzt bekommt die Werkstatt ihre id
        session.refresh(werkstatt)

        preisliste = [
            ("Bremsbeläge vorne", 5500, "Satz"),
            ("Bremsscheiben vorne", 12000, "Satz"),
            ("Motoröl 5W-30", 1250, "Liter"),
            ("Ölfilter", 1400, "Stück"),
        ]
        for bezeichnung, preis, einheit in preisliste:
            session.add(Preisposition(
                werkstatt_id=werkstatt.id, bezeichnung=bezeichnung,
                art=Positionsart.TEIL, preis_cent=preis, einheit=einheit,
            ))

        kunde = Kunde(werkstatt_id=werkstatt.id, name="Max Mustermann", telefon="0171 1234567",
                      strasse="Musterweg 5", plz="27751", ort="Delmenhorst")
        session.add(kunde)
        session.commit()
        session.refresh(kunde)

        auto = Fahrzeug(werkstatt_id=werkstatt.id, kunde_id=kunde.id,
                        kennzeichen="OL-AB 123", marke="VW", modell="Golf 7", km_stand=98500)
        session.add(auto)
        session.commit()
        session.refresh(auto)

        session.add(Auftrag(werkstatt_id=werkstatt.id, fahrzeug_id=auto.id,
                            befund="Bremsen vorne quietschen, Bremsbeläge fast runter."))
        session.commit()

        # Login fuer die Musterwerkstatt (nur zum Ausprobieren!)
        nutzer_anlegen(session, werkstatt.id, DEMO_EMAIL, DEMO_PASSWORT, name="Meister")
        print("Beispieldaten angelegt.")
        print(f"Anmelden mit:  {DEMO_EMAIL}  /  Passwort: {DEMO_PASSWORT}")


if __name__ == "__main__":
    beispieldaten_anlegen()
