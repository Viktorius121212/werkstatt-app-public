"""Tests fuer Baustein 2: KVA aus Befund. Laufen OHNE echte KI (Fake-KI)."""

from sqlmodel import select

from app.ki import hole_ki, json_aus_antwort, vorschlag_ohne_ki
from app.main import app
from app.modelle import Auftrag, Fahrzeug, Kunde, Preisposition, Werkstatt


def lege_auftrag_an(session):
    """Kleine Preisliste + Kunde + Auto + Auftrag in der Testwerkstatt.

    Gibt es die Testwerkstatt (aus conftest.py) noch nicht, wird sie angelegt.
    """
    werkstatt = session.exec(select(Werkstatt).where(Werkstatt.name == "Testwerkstatt")).first()
    if werkstatt is None:
        werkstatt = Werkstatt(name="Testwerkstatt", email="t@example.com", stundensatz_cent=10000)
        session.add(werkstatt)
        session.commit()
    belaege = Preisposition(werkstatt_id=werkstatt.id, bezeichnung="Bremsbeläge vorne",
                            preis_cent=5500, einheit="Satz")
    oel = Preisposition(werkstatt_id=werkstatt.id, bezeichnung="Motoröl 5W-30",
                        preis_cent=1250, einheit="Liter")
    kunde = Kunde(werkstatt_id=werkstatt.id, name="Erika")
    session.add_all([belaege, oel, kunde])
    session.commit()
    auto = Fahrzeug(werkstatt_id=werkstatt.id, kunde_id=kunde.id,
                    kennzeichen="OL-X 1", marke="VW", modell="Golf")
    session.add(auto)
    session.commit()
    auftrag = Auftrag(werkstatt_id=werkstatt.id, fahrzeug_id=auto.id,
                      befund="Bremsbelaege vorne verschlissen")
    session.add(auftrag)
    session.commit()
    return auftrag, belaege


def fake_ki_mit_vorschlag(vorschlag):
    """Baut eine Fake-KI, die immer genau diesen Vorschlag liefert."""
    def fake_ki(befund, preisliste):
        return vorschlag, "ki"
    return fake_ki


def test_kva_aus_befund(client, session):
    auftrag, belaege = lege_auftrag_an(session)
    app.dependency_overrides[hole_ki] = lambda: fake_ki_mit_vorschlag({
        "teile": [{"preisposition_id": belaege.id, "menge": 1}],
        "arbeit": [{"bezeichnung": "Belaege wechseln", "stunden": 1.5}],
    })

    antwort = client.post(f"/auftraege/{auftrag.id}/kva", json={})
    assert antwort.status_code == 200
    kva = antwort.json()
    assert kva["status"] == "entwurf"
    assert len(kva["positionen"]) == 2
    # 55,00 EUR Belaege + 1,5 Std x 100,00 EUR = 205,00 EUR
    assert kva["netto_cent"] == 20500


def test_ki_kann_keine_preise_erfinden(client, session):
    auftrag, belaege = lege_auftrag_an(session)
    app.dependency_overrides[hole_ki] = lambda: fake_ki_mit_vorschlag({
        # Preis von der KI wird ignoriert, id 999 gibt es nicht
        "teile": [{"preisposition_id": belaege.id, "menge": 1, "preis_cent": 1},
                  {"preisposition_id": 999, "menge": 1}],
        "arbeit": [],
    })
    kva = client.post(f"/auftraege/{auftrag.id}/kva", json={}).json()
    assert len(kva["positionen"]) == 1
    assert kva["positionen"][0]["einzelpreis_cent"] == 5500


def test_entwurf_bearbeiten_und_freigeben(client, session):
    auftrag, belaege = lege_auftrag_an(session)
    app.dependency_overrides[hole_ki] = lambda: fake_ki_mit_vorschlag({
        "teile": [{"preisposition_id": belaege.id, "menge": 1}], "arbeit": []})
    kva = client.post(f"/auftraege/{auftrag.id}/kva", json={}).json()
    kva_id = kva["id"]
    pos_id = kva["positionen"][0]["id"]

    # aendern: 2 Saetze statt 1
    kva = client.patch(f"/kva/{kva_id}/positionen/{pos_id}", json={"menge": 2}).json()
    assert kva["netto_cent"] == 11000
    # hinzufuegen
    kva = client.post(f"/kva/{kva_id}/positionen",
                      json={"bezeichnung": "Entsorgung", "einzelpreis_cent": 500}).json()
    assert kva["netto_cent"] == 11500
    # loeschen
    kva = client.delete(f"/kva/{kva_id}/positionen/{pos_id}").json()
    assert kva["netto_cent"] == 500
    # freigeben -> danach gesperrt
    assert client.post(f"/kva/{kva_id}/freigeben").json()["status"] == "freigegeben"
    antwort = client.post(f"/kva/{kva_id}/positionen",
                          json={"bezeichnung": "Nachtrag", "einzelpreis_cent": 100})
    assert antwort.status_code == 409


def test_ohne_ki_stichwortsuche(session):
    _, belaege = lege_auftrag_an(session)
    vorschlag = vorschlag_ohne_ki("Bremsbelaege vorne runter", [belaege])
    assert vorschlag["teile"] == [{"preisposition_id": belaege.id, "menge": 1}]


def test_json_aus_geschwaetziger_ki_antwort():
    text = 'Okay, hier ist mein Vorschlag:\n```json\n{"teile": [], "arbeit": []}\n```'
    assert json_aus_antwort(text) == {"teile": [], "arbeit": []}


def test_stichwortsuche_mit_und_ohne_umlaute(session):
    _, belaege = lege_auftrag_an(session)   # heisst "Bremsbeläge vorne"
    for befund in ["Bremsbeläge runter", "BREMSBELAEGE runter"]:
        vorschlag = vorschlag_ohne_ki(befund, [belaege])
        assert vorschlag["teile"] == [{"preisposition_id": belaege.id, "menge": 1}]
