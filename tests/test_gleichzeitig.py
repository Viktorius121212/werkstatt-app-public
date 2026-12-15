"""Tests: Zwei Leute arbeiten gleichzeitig (Zustaendig, KVA-Stand, Rechnungsnummern)."""

import threading
from datetime import date

from sqlmodel import Session, SQLModel, create_engine, select

from app.ki import hole_ki
from app.main import app
from app.modelle import (Auftrag, Fahrzeug, Kostenvoranschlag, KundenEntscheidung, KVAStatus,
                         Kunde, KVAPosition, Nutzer, Rechnung, Werkstatt)
from app.rechnung import RechnungFehler, rechnung_erstellen
from app.sicherheit import passwort_hashen
from tests.test_kva import fake_ki_mit_vorschlag, lege_auftrag_an

from fastapi.testclient import TestClient


def zweiter_kollege(session, werkstatt, anonym_session):
    """Legt "Tom" in derselben Werkstatt an und gibt einen angemeldeten Browser fuer ihn zurueck."""
    session.add(Nutzer(werkstatt_id=werkstatt.id, email="tom@test.de", name="Tom",
                       passwort_hash=passwort_hashen("geheim123")))
    session.commit()
    tom = TestClient(app)
    tom.post("/login", data={"email": "tom@test.de", "passwort": "geheim123"})
    return tom


def entwurf(client, session):
    auftrag, belaege = lege_auftrag_an(session)
    app.dependency_overrides[hole_ki] = lambda: fake_ki_mit_vorschlag({
        "teile": [{"preisposition_id": belaege.id, "menge": 1}], "arbeit": []})
    return auftrag, client.post(f"/auftraege/{auftrag.id}/kva", json={}).json()


# --- Zustaendig -----------------------------------------------------------------------

def test_neuer_auftrag_gehoert_dem_ersteller(client, session, werkstatt):
    tom = zweiter_kollege(session, werkstatt, session)
    tom.post("/meister/auftraege/neu", data={"kennzeichen": "HB-M 1", "kunde_name": "Moped"})
    client.post("/meister/auftraege/neu", data={"kennzeichen": "OL-A 2", "kunde_name": "Auto"})

    alle = client.get("/meister").text
    assert "HB-M 1" in alle and "OL-A 2" in alle
    assert "👤 Tom" in alle
    meine = client.get("/meister?nur=meine").text
    assert "OL-A 2" in meine and "HB-M 1" not in meine
    toms = tom.get("/meister?nur=meine").text
    assert "HB-M 1" in toms and "OL-A 2" not in toms


def test_zustaendig_aendern(client, session, werkstatt):
    zweiter_kollege(session, werkstatt, session)
    tom_id = session.exec(select(Nutzer).where(Nutzer.email == "tom@test.de")).one().id
    client.post("/meister/auftraege/neu", data={"kennzeichen": "OL-A 2", "kunde_name": "Auto"})
    auftrag = session.exec(select(Auftrag)).one()

    client.post(f"/meister/auftraege/{auftrag.id}/zustaendig", data={"zustaendig_id": str(tom_id)})
    session.refresh(auftrag)
    assert auftrag.zustaendig_id == tom_id
    client.post(f"/meister/auftraege/{auftrag.id}/zustaendig", data={"zustaendig_id": ""})
    session.refresh(auftrag)
    assert auftrag.zustaendig_id is None


def test_niemand_aus_fremder_werkstatt_zustaendig(client, session):
    fremd = Werkstatt(name="Fremd", email="f@x.de")
    session.add(fremd)
    session.commit()
    fremder = Nutzer(werkstatt_id=fremd.id, email="f@x.de", passwort_hash="x")
    session.add(fremder)
    session.commit()
    antwort = client.post("/meister/auftraege/neu", data={
        "kennzeichen": "X 1", "kunde_name": "X", "zustaendig_id": str(fremder.id)})
    assert antwort.status_code == 400


# --- Gleichzeitig am selben KVA ---------------------------------------------------------

def test_aenderung_mit_altem_stand_wird_abgelehnt(client, session, werkstatt):
    tom = zweiter_kollege(session, werkstatt, session)
    _, kva = entwurf(client, session)
    pos = kva["positionen"][0]["id"]
    stand = kva["stand"]

    # Tom aendert zuerst ...
    antwort = tom.patch(f"/kva/{kva['id']}/positionen/{pos}?stand={stand}", json={"menge": 2})
    assert antwort.status_code == 200
    assert antwort.json()["stand"] == stand + 1

    # ... dann ich mit meinem alten Stand: wird NICHT still ueberschrieben
    antwort = client.patch(f"/kva/{kva['id']}/positionen/{pos}?stand={stand}", json={"menge": 5})
    assert antwort.status_code == 409
    assert "Tom hat diesen KVA inzwischen geändert" in antwort.json()["detail"]
    assert session.get(KVAPosition, pos).menge == 2

    # Senden mit altem Stand geht auch nicht -> Meldung auf der Seite
    seite = client.post(f"/meister/kva/{kva['id']}/freigeben", data={"stand": str(stand)})
    assert "inzwischen geändert" in seite.text
    assert session.get(Kostenvoranschlag, kva["id"]).status == KVAStatus.ENTWURF


def test_eigene_aenderungen_hintereinander_klappen(client, session):
    _, kva = entwurf(client, session)
    pos = kva["positionen"][0]["id"]
    stand = kva["stand"]
    for menge in [2, 3, 4]:
        antwort = client.patch(f"/kva/{kva['id']}/positionen/{pos}?stand={stand}",
                               json={"menge": menge})
        assert antwort.status_code == 200
        stand = antwort.json()["stand"]
    assert client.post(f"/meister/kva/{kva['id']}/freigeben",
                       data={"stand": str(stand)}).status_code == 200
    assert session.get(Kostenvoranschlag, kva["id"]).status == KVAStatus.FREIGEGEBEN


def test_hinweis_wer_gerade_bearbeitet(client, session, werkstatt):
    tom = zweiter_kollege(session, werkstatt, session)
    _, kva = entwurf(client, session)

    tom.get(f"/meister/kva/{kva['id']}")               # Tom oeffnet den KVA
    seite = client.get(f"/meister/kva/{kva['id']}").text
    assert 'id="andere-namen">Tom<' in seite

    meldung = client.post(f"/kva/{kva['id']}/anwesend").json()
    assert meldung["andere"] == ["Tom"]

    tom.post(f"/kva/{kva['id']}/verlassen")             # Tom schliesst die Seite
    assert client.post(f"/kva/{kva['id']}/anwesend").json()["andere"] == []


# --- Rechnungsnummern bei gleichzeitigem Klick -----------------------------------------------

def test_rechnungsnummern_gleichzeitig_lueckenlos(tmp_path):
    """Echte Datei-Datenbank, 8 Klicks gleichzeitig (2 davon auf denselben KVA)."""
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}",
                           connect_args={"check_same_thread": False, "timeout": 30})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        w = Werkstatt(name="W", email="w@x.de", strasse="A 1", plz="1", ort="O",
                      steuernummer="1/2/3")
        s.add(w)
        s.commit()
        k = Kunde(werkstatt_id=w.id, name="K", strasse="B 2", plz="2", ort="P")
        s.add(k)
        s.commit()
        f = Fahrzeug(werkstatt_id=w.id, kunde_id=k.id, kennzeichen="X", marke="VW", modell="Golf")
        s.add(f)
        s.commit()
        kva_ids = []
        for _ in range(7):
            a = Auftrag(werkstatt_id=w.id, fahrzeug_id=f.id)
            s.add(a)
            s.commit()
            kva = Kostenvoranschlag(werkstatt_id=w.id, auftrag_id=a.id,
                                    status=KVAStatus.FREIGEGEBEN,
                                    kunde_entscheidung=KundenEntscheidung.ANGENOMMEN)
            s.add(kva)
            s.commit()
            s.add(KVAPosition(werkstatt_id=w.id, kva_id=kva.id, bezeichnung="Teil",
                              einzelpreis_cent=1000))
            s.commit()
            kva_ids.append(kva.id)

    start = threading.Barrier(8)
    fehler = []

    def klick(kva_id):
        with Session(engine) as s:
            start.wait()  # alle gleichzeitig los
            try:
                rechnung_erstellen(s, s.get(Kostenvoranschlag, kva_id), date(2026, 12, 15))
            except RechnungFehler as e:
                fehler.append(str(e))

    threads = [threading.Thread(target=klick, args=(i,)) for i in kva_ids + [kva_ids[0]]]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    with Session(engine) as s:
        nummern = sorted(r.nummer for r in s.exec(select(Rechnung)).all())
        assert nummern == [1, 2, 3, 4, 5, 6, 7]          # eindeutig und ohne Luecke
        assert s.exec(select(Werkstatt)).one().naechste_rechnungsnummer == 8
    assert len(fehler) == 1                                # der doppelte Klick bekam eine Meldung
