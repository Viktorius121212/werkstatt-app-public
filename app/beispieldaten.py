"""
Fuellt die Datenbank mit ein paar Beispieldaten zum Ausprobieren.

Starten mit:   python -m app.beispieldaten
"""

from datetime import date

from sqlmodel import Session, select

from app.datenbank import datenbank_vorbereiten_oder_meldung, engine
from app.modelle import Auftrag, Fahrzeug, Kunde, Positionsart, Preisposition, Werkstatt
from app.verwaltung import nutzer_anlegen

# Nur fuer den Test auf dem eigenen Laptop. Auf dem Server NICHT benutzen.
DEMO_EMAIL = "meister@musterwerkstatt.de"
DEMO_EMAIL_2 = "tom@musterwerkstatt.de"
DEMO_EMAIL_BETREIBER = "betreiber@werkstatt-app.local"
DEMO_PASSWORT = "werkstatt123"


def beispieldaten_anlegen() -> None:
    datenbank_vorbereiten_oder_meldung()
    with Session(engine) as session:
        # Nicht doppelt anlegen, wenn das Skript zweimal laeuft
        if session.exec(select(Werkstatt)).first():
            print("Es gibt schon Daten, ich mache nichts.")
            return

        werkstatt = Werkstatt(
            name="Musterwerkstatt", email="info@musterwerkstatt.de", inhaber="Inh. Hans Muster",
            strasse="Hauptstraße 1", plz="27777", ort="Ganderkesee", telefon="04222 12345",
            steuernummer="56/123/45678", iban="DE02 1203 0000 0000 2020 51", bank="Musterbank",
            aw_preis_cent=1582, aw_pro_stunde=12,
        )
        session.add(werkstatt)
        session.commit()        # jetzt bekommt die Werkstatt ihre id
        session.refresh(werkstatt)

        preisliste = [
            ("Bremsbeläge vorne", 5500, "Satz", "0 986 494 712"),
            ("Bremsscheiben vorne", 12000, "Satz", "0 986 479 S47"),
            ("Bremsflüssigkeit DOT 4", 950, "Liter", "1 987 479 107"),
            ("Motoröl 5W-30", 1250, "Liter", None),
            ("Ölfilter", 1400, "Stück", "F 026 407 157"),
            ("Luftfilter", 2200, "Stück", "F 026 400 287"),
            ("Zündkerze", 1290, "Stück", "0 242 236 565"),
            ("Kette mit Ritzel und Kettenrad (Kettensatz)", 18900, "Satz", None),
        ]
        for bezeichnung, preis, einheit, artikelnummer in preisliste:
            session.add(Preisposition(
                werkstatt_id=werkstatt.id, bezeichnung=bezeichnung, artikelnummer=artikelnummer,
                art=Positionsart.TEIL, preis_cent=preis, einheit=einheit,
            ))

        kunde = Kunde(werkstatt_id=werkstatt.id, name="Max Mustermann", telefon="0171 1234567",
                      strasse="Musterweg 5", plz="27751", ort="Delmenhorst")
        session.add(kunde)
        session.commit()
        session.refresh(kunde)

        auto = Fahrzeug(werkstatt_id=werkstatt.id, kunde_id=kunde.id,
                        kennzeichen="OL-AB 123", marke="VW", modell="Golf 7", km_stand=98500,
                        fin="WVWZZZAUZFW123456", erstzulassung=date(2015, 3, 12))
        session.add(auto)
        session.commit()
        session.refresh(auto)

        # Logins (nur zum Ausprobieren!): Hans ist Chef (Autos), Tom Mitarbeiter (Motorraeder)
        hans = nutzer_anlegen(session, werkstatt.id, DEMO_EMAIL, DEMO_PASSWORT, name="Hans",
                              rolle="chef")
        tom = nutzer_anlegen(session, werkstatt.id, DEMO_EMAIL_2, DEMO_PASSWORT, name="Tom")
        # Betreiber (du): sieht das Fehlerprotokoll, taucht nicht bei "Zustaendig" auf
        betreiber = nutzer_anlegen(session, werkstatt.id, DEMO_EMAIL_BETREIBER, DEMO_PASSWORT,
                                   name="Betreiber")
        betreiber.betreiber = True
        session.add(betreiber)

        session.add(Auftrag(werkstatt_id=werkstatt.id, fahrzeug_id=auto.id, zustaendig_id=hans.id,
                            befund="Bremsen vorne quietschen, Bremsbeläge fast runter."))

        bikerin = Kunde(werkstatt_id=werkstatt.id, name="Erika Schmidt", telefon="0160 7654321",
                        strasse="Am Deich 3", plz="27749", ort="Delmenhorst")
        session.add(bikerin)
        session.commit()
        motorrad = Fahrzeug(werkstatt_id=werkstatt.id, kunde_id=bikerin.id, kennzeichen="DEL-EK 7",
                            marke="Honda", modell="CB 500 F", km_stand=23400,
                            erstzulassung=date(2019, 5, 2))
        session.add(motorrad)
        session.commit()
        session.add(Auftrag(werkstatt_id=werkstatt.id, fahrzeug_id=motorrad.id, zustaendig_id=tom.id,
                            befund="Ölwechsel mit Ölfilter, Inspektion."))
        session.commit()

        print("Beispieldaten angelegt.")
        print(f"Anmelden als Hans (Chef):      {DEMO_EMAIL}  /  Passwort: {DEMO_PASSWORT}")
        print(f"Anmelden als Tom (Mitarbeiter): {DEMO_EMAIL_2}  /  Passwort: {DEMO_PASSWORT}")
        print(f"Anmelden als Betreiber (du):    {DEMO_EMAIL_BETREIBER}  /  Passwort: {DEMO_PASSWORT}")

if __name__ == "__main__":
    beispieldaten_anlegen()
