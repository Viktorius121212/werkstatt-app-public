"""Tests: Kann man Daten speichern und wiederfinden?"""

from sqlmodel import select

from app.modelle import Auftrag, Auftragsstatus, Fahrzeug, Kunde, Preisposition, Werkstatt


def lege_werkstatt_an(session, name="Testwerkstatt"):
    werkstatt = Werkstatt(name=name, email="test@example.com")
    session.add(werkstatt)
    session.commit()
    session.refresh(werkstatt)
    return werkstatt


def test_werkstatt_bekommt_id_und_standardsatz(session):
    werkstatt = lege_werkstatt_an(session)
    assert werkstatt.id is not None
    assert werkstatt.stundensatz_cent == 9500


def test_auftrag_startet_als_offen(session):
    werkstatt = lege_werkstatt_an(session)
    kunde = Kunde(werkstatt_id=werkstatt.id, name="Erika")
    session.add(kunde)
    session.commit()
    auto = Fahrzeug(werkstatt_id=werkstatt.id, kunde_id=kunde.id,
                    kennzeichen="HB-XY 1", marke="BMW", modell="R 1250 GS", km_stand=0)
    session.add(auto)
    session.commit()

    auftrag = Auftrag(werkstatt_id=werkstatt.id, fahrzeug_id=auto.id, befund="Kette laengt sich")
    session.add(auftrag)
    session.commit()
    session.refresh(auftrag)

    assert auftrag.status == Auftragsstatus.OFFEN


def test_daten_der_werkstaetten_bleiben_getrennt(session):
    a = lege_werkstatt_an(session, "Werkstatt A")
    b = lege_werkstatt_an(session, "Werkstatt B")
    session.add(Preisposition(werkstatt_id=a.id, bezeichnung="Oelfilter", preis_cent=1400))
    session.add(Preisposition(werkstatt_id=b.id, bezeichnung="Luftfilter", preis_cent=2200))
    session.commit()

    nur_a = session.exec(select(Preisposition).where(Preisposition.werkstatt_id == a.id)).all()
    assert [p.bezeichnung for p in nur_a] == ["Oelfilter"]




def test_fahrzeug_hat_kilometerstand(session):
    werkstatt = lege_werkstatt_an(session)
    kunde = Kunde(werkstatt_id=werkstatt.id, name="Erika")
    session.add(kunde)
    session.commit()
    auto = Fahrzeug(werkstatt_id=werkstatt.id, kunde_id=kunde.id,
                    kennzeichen="HB-XY 1", marke="BMW", modell="R 1250 GS", km_stand=85000)
    session.add(auto)
    session.commit()


    assert auto.km_stand == 85000