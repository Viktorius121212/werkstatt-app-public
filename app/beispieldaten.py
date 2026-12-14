"""
Fuellt die Datenbank mit ein paar Beispieldaten zum Ausprobieren.

Starten mit:   python -m app.beispieldaten
"""

from sqlmodel import Session, select

from app.datenbank import engine, tabellen_anlegen
from app.modelle import Auftrag, Fahrzeug, Kunde, Positionsart, Preisposition, Werkstatt


def beispieldaten_anlegen() -> None:
    tabellen_anlegen()
    with Session(engine) as session:
        # Nicht doppelt anlegen, wenn das Skript zweimal laeuft
        if session.exec(select(Werkstatt)).first():
            print("Es gibt schon Daten, ich mache nichts.")
            return

        werkstatt = Werkstatt(name="Musterwerkstatt", email="info@musterwerkstatt.de")
        session.add(werkstatt)
        session.commit()        # jetzt bekommt die Werkstatt ihre id
        session.refresh(werkstatt)

        preisliste = [
            ("Bremsbelaege vorne", 5500, "Satz"),
            ("Bremsscheiben vorne", 12000, "Satz"),
            ("Motoroel 5W-30", 1250, "Liter"),
            ("Oelfilter", 1400, "Stueck"),
        ]
        for bezeichnung, preis, einheit in preisliste:
            session.add(Preisposition(
                werkstatt_id=werkstatt.id, bezeichnung=bezeichnung,
                art=Positionsart.TEIL, preis_cent=preis, einheit=einheit,
            ))

        kunde = Kunde(werkstatt_id=werkstatt.id, name="Max Mustermann")
        session.add(kunde)
        session.commit()
        session.refresh(kunde)

        auto = Fahrzeug(werkstatt_id=werkstatt.id, kunde_id=kunde.id,
                        kennzeichen="OL-AB 123", marke="VW", modell="Golf 7")
        session.add(auto)
        session.commit()
        session.refresh(auto)

        session.add(Auftrag(werkstatt_id=werkstatt.id, fahrzeug_id=auto.id,
                            befund="Bremsen vorne quietschen, Belaege fast runter."))
        session.commit()
        print("Beispieldaten angelegt.")


if __name__ == "__main__":
    beispieldaten_anlegen()
