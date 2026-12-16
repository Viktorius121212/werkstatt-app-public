"""Tests fuer Baustein 5: Rechnung als PDF, Nummern, Pflichtangaben, Stammdaten."""

from datetime import date

from app.modelle import Auftrag, Auftragsstatus, Fahrzeug, Kunde, Rechnung, Werkstatt
from app.rechnung import euro
from tests.test_kundenlink import freigegebener_kva


def stammdaten_eintragen(session, kva):
    """Werkstatt und Kunde bekommen alles, was auf eine Rechnung muss."""
    werkstatt = session.get(Werkstatt, kva.werkstatt_id)
    werkstatt.strasse, werkstatt.plz, werkstatt.ort = "Hauptstr. 1", "27777", "Ganderkesee"
    werkstatt.steuernummer = "56/123/45678"
    werkstatt.iban = "DE02120300000000202051"
    auftrag = session.get(Auftrag, kva.auftrag_id)
    kunde = session.get(Kunde, session.get(Fahrzeug, auftrag.fahrzeug_id).kunde_id)
    kunde.strasse, kunde.plz, kunde.ort = "Musterweg 5", "27751", "Delmenhorst"
    session.add_all([werkstatt, kunde])
    session.commit()


def angenommener_kva(client, session):
    kva = freigegebener_kva(client, session)
    client.post(f"/k/{kva.kunden_token}/annehmen")
    session.refresh(kva)
    return kva


def test_rechnung_erstellen_und_pdf_laden(client, session):
    kva = angenommener_kva(client, session)
    stammdaten_eintragen(session, kva)

    seite = client.post(f"/meister/kva/{kva.id}/rechnung", data={"leistungsdatum": "2026-12-14"})
    assert "RE-00001" in seite.text

    rechnung = session.exec(Rechnung.__table__.select()).first()
    assert rechnung.brutto_cent == 6545
    assert rechnung.leistungsdatum == date(2026, 12, 14)
    assert session.get(Auftrag, kva.auftrag_id).status == Auftragsstatus.ABGERECHNET

    pdf = client.get(f"/meister/rechnungen/{rechnung.id}.pdf")
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF")
    assert "Rechnung_RE-00001.pdf" in pdf.headers["content-disposition"]


def test_nur_eine_rechnung_pro_kva(client, session):
    kva = angenommener_kva(client, session)
    stammdaten_eintragen(session, kva)
    client.post(f"/meister/kva/{kva.id}/rechnung", data={"leistungsdatum": "2026-12-14"})
    seite = client.post(f"/meister/kva/{kva.id}/rechnung", data={"leistungsdatum": "2026-12-14"})
    assert "gibt es schon die Rechnung RE-00001" in seite.text
    assert len(session.exec(Rechnung.__table__.select()).all()) == 1


def zweiter_angenommener_kva(client, session, erster_kva):
    """Noch ein Auftrag fuer dasselbe Auto (also dieselbe Werkstatt), KVA angenommen."""
    alt = session.get(Auftrag, erster_kva.auftrag_id)
    auftrag = Auftrag(werkstatt_id=alt.werkstatt_id, fahrzeug_id=alt.fahrzeug_id, befund="Ölwechsel")
    session.add(auftrag)
    session.commit()
    kva_id = client.post(f"/auftraege/{auftrag.id}/kva", json={}).json()["id"]
    token = client.post(f"/kva/{kva_id}/freigeben").json()["kunden_token"]
    client.post(f"/k/{token}/annehmen")
    return kva_id


def test_nummern_laufen_lueckenlos_hoch(client, session):
    kva1 = angenommener_kva(client, session)
    stammdaten_eintragen(session, kva1)
    kva2_id = zweiter_angenommener_kva(client, session, kva1)

    client.post(f"/meister/kva/{kva1.id}/rechnung", data={"leistungsdatum": "2026-12-14"})
    seite = client.post(f"/meister/kva/{kva2_id}/rechnung", data={"leistungsdatum": "2026-12-15"})
    assert "RE-00002" in seite.text
    nummern = [r.nummer for r in session.exec(Rechnung.__table__.select()).all()]
    assert sorted(nummern) == [1, 2]
    assert session.get(Werkstatt, kva1.werkstatt_id).naechste_rechnungsnummer == 3


def test_fehlende_pflichtangaben_werden_angezeigt(client, session):
    kva = angenommener_kva(client, session)   # ohne Stammdaten
    seite = client.post(f"/meister/kva/{kva.id}/rechnung", data={"leistungsdatum": "2026-12-14"})
    assert "Für die Rechnung fehlt noch" in seite.text
    assert "Steuernummer oder USt-IdNr." in seite.text
    assert "Kunde: Straße" in seite.text
    assert session.exec(Rechnung.__table__.select()).first() is None
    # Nummer wurde NICHT verbraucht
    assert session.get(Werkstatt, kva.werkstatt_id).naechste_rechnungsnummer == 1


def test_keine_rechnung_ohne_zustimmung(client, session):
    kva = freigegebener_kva(client, session)   # Kunde hat noch nicht geantwortet
    stammdaten_eintragen(session, kva)
    seite = client.post(f"/meister/kva/{kva.id}/rechnung", data={"leistungsdatum": "2026-12-14"})
    assert "noch nicht angenommen" in seite.text


def test_euro_mit_tausenderpunkt():
    assert euro(123456) == "1.234,56 €"
    assert euro(5) == "0,05 €"


def test_einstellungen_speichern(client, session):
    kva = freigegebener_kva(client, session)
    client.post("/meister/einstellungen", data={
        "name": "Neue Werkstatt", "email": "neu@example.com", "strasse": "Weg 2",
        "plz": "12345", "ort": "Berlin", "ust_id": "DE123456789",
        "stundensatz": "89,50", "zahlungsziel_tage": "7",
    })
    werkstatt = session.get(Werkstatt, kva.werkstatt_id)
    session.refresh(werkstatt)
    assert werkstatt.name == "Neue Werkstatt"
    assert werkstatt.stundensatz_cent == 8950
    assert werkstatt.steuernummer is None
    assert "DE123456789" in client.get("/meister/einstellungen").text


def test_neuer_auftrag_und_bekanntes_kennzeichen(client, session):
    freigegebener_kva(client, session)   # legt Werkstatt + "OL-X 1" an
    antwort = client.post("/meister/auftraege/neu", data={
        "kennzeichen": "hb-ab 99", "marke": "BMW", "modell": "R 1250 GS", "km_stand": "12.000",
        "kunde_name": "Hans", "kunde_telefon": "0171 2", "befund": "Kette lang",
    })
    assert antwort.status_code == 200
    assert "HB-AB 99" in antwort.text
    assert "12.000 km" in antwort.text

    # Gleiches Kennzeichen anders geschrieben -> gleiches Fahrzeug, kein neuer Kunde
    kunden_vorher = len(session.exec(Kunde.__table__.select()).all())
    client.post("/meister/auftraege/neu", data={"kennzeichen": "HB AB99", "kunde_name": "egal"})
    assert len(session.exec(Kunde.__table__.select()).all()) == kunden_vorher


def test_kundendaten_bearbeiten(client, session):
    kva = freigegebener_kva(client, session)
    client.post(f"/meister/auftraege/{kva.auftrag_id}/daten", data={
        "kennzeichen": "OL-X 1", "marke": "VW", "modell": "Golf", "km_stand": "5000",
        "kunde_name": "Erika Muster", "kunde_strasse": "Weg 1", "kunde_plz": "27777",
        "kunde_ort": "Ganderkesee",
    })
    fahrzeug = session.get(Fahrzeug, session.get(Auftrag, kva.auftrag_id).fahrzeug_id)
    session.refresh(fahrzeug)
    kunde = session.get(Kunde, fahrzeug.kunde_id)
    session.refresh(kunde)
    assert kunde.name == "Erika Muster"
    assert kunde.ort == "Ganderkesee"
    assert fahrzeug.km_stand == 5000


def test_preisliste_hinzufuegen_aendern_entfernen(client, session):
    freigegebener_kva(client, session)
    client.post("/meister/preisliste", data={"bezeichnung": "Zündkerze", "preis": "12,50",
                                             "einheit": "Stück"})
    seite = client.get("/meister/preisliste").text
    assert "Zündkerze" in seite and "12,50" in seite

    from app.modelle import Preisposition
    from sqlmodel import select
    kerze = session.exec(select(Preisposition).where(Preisposition.bezeichnung == "Zündkerze")).one()
    client.post(f"/meister/preisliste/{kerze.id}", data={"bezeichnung": "Zündkerze",
                                                        "preis": "13", "einheit": "Stück"})
    session.refresh(kerze)
    assert kerze.preis_cent == 1300
    client.post(f"/meister/preisliste/{kerze.id}/entfernen")
    assert 'value="Zündkerze"' not in client.get("/meister/preisliste").text


def zwei_rechnungen(client, session):
    kva1 = angenommener_kva(client, session)
    stammdaten_eintragen(session, kva1)
    kva2_id = zweiter_angenommener_kva(client, session, kva1)
    client.post(f"/meister/kva/{kva1.id}/rechnung", data={"leistungsdatum": "2026-12-01"})
    client.post(f"/meister/kva/{kva2_id}/rechnung", data={"leistungsdatum": "2026-12-15"})
    return session.exec(Rechnung.__table__.select().order_by(Rechnung.nummer)).all()


def test_rechnung_erst_ansehen_dann_herunterladen(client, session):
    r1, _ = zwei_rechnungen(client, session)
    seite = client.get(f"/meister/rechnungen/{r1.id}")
    assert seite.status_code == 200
    assert "Rechnung RE-00001" in seite.text
    assert "Bremsbeläge vorne" in seite.text
    assert "Herunterladen" in seite.text and "Drucken" in seite.text

    ansehen = client.get(f"/meister/rechnungen/{r1.id}.pdf")
    assert ansehen.headers["content-disposition"].startswith("inline")
    laden = client.get(f"/meister/rechnungen/{r1.id}.pdf?herunterladen=1")
    assert laden.headers["content-disposition"].startswith("attachment")

    # Liste fuehrt zur Ansicht, nicht direkt zum Download
    assert f'href="/meister/rechnungen/{r1.id}"' in client.get("/meister/rechnungen").text


def test_rechnungen_suchen(client, session):
    zwei_rechnungen(client, session)

    def gefunden(**filter):
        text = client.get("/meister/rechnungen", params=filter).text
        return [n for n in ["RE-00001", "RE-00002"] if f"<strong>{n}</strong>" in text]

    assert gefunden() == ["RE-00001", "RE-00002"]
    assert gefunden(suche="re-00002") == ["RE-00002"]
    assert gefunden(suche="erika") == ["RE-00001", "RE-00002"]       # Kunde
    assert gefunden(suche="olx1") == ["RE-00001", "RE-00002"]        # Kennzeichen ohne Striche
    assert gefunden(suche="niemand") == []
    from app.rechnung import heute as heute_berlin
    heute = heute_berlin().isoformat()
    assert gefunden(von=heute, bis=heute) == ["RE-00001", "RE-00002"]
    assert gefunden(bis="2000-01-01") == []
    assert "Keine Rechnung gefunden" in client.get("/meister/rechnungen?suche=niemand").text
