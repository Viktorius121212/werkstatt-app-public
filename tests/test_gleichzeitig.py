"""Tests: Zwei Leute arbeiten gleichzeitig (Zustaendig, KVA-Stand, Rechnungsnummern)."""

import threading
from datetime import date, datetime, timedelta, timezone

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


# --- Zwei druecken gleichzeitig "KVA erstellen" ----------------------------------------------

def test_kein_zweiter_entwurf_fuer_denselben_auftrag(client, session, werkstatt):
    tom = zweiter_kollege(session, werkstatt, session)
    auftrag, kva = entwurf(client, session)

    # Tom drueckt danach auch "KVA erstellen" -> landet beim vorhandenen Entwurf
    antwort = tom.post(f"/meister/auftraege/{auftrag.id}/kva", data={"befund": "Bremsen"},
                       follow_redirects=False)
    assert antwort.status_code == 303
    assert antwort.headers["location"] == f"/meister/kva/{kva['id']}?meldung=entwurf_vorhanden"
    assert len(session.exec(select(Kostenvoranschlag)).all()) == 1
    # Ueber die Schnittstelle genauso: 409 statt zweitem KVA
    assert tom.post(f"/auftraege/{auftrag.id}/kva", json={}).status_code == 409

    # Auftragsseite zeigt keinen zweiten Knopf, sondern den Weg zum Entwurf
    seite = tom.get(f"/meister/auftraege/{auftrag.id}").text
    assert "Zum offenen Entwurf" in seite




def test_waehrend_die_ki_denkt_wartet_der_zweite(client, session, werkstatt):
    tom = zweiter_kollege(session, werkstatt, session)
    auftrag, belaege = lege_auftrag_an(session)
    hans = session.exec(select(Nutzer).where(Nutzer.email == "meister@test.de")).one()

    # Hans hat gerade "KVA erstellen" gedrueckt, die KI denkt noch (Schild haengt)
    auftrag.kva_in_arbeit_von_id = hans.id
    auftrag.kva_in_arbeit_seit = datetime.now(timezone.utc)
    session.add(auftrag)
    session.commit()

    antwort = tom.post(f"/meister/auftraege/{auftrag.id}/kva", data={"befund": "Bremsen"})
    assert "<b>meister@test.de</b> erstellt gerade einen KVA" in antwort.text
    assert session.exec(select(Kostenvoranschlag)).all() == []

    seite = tom.get(f"/meister/auftraege/{auftrag.id}").text
    assert "<b>meister@test.de</b> erstellt gerade einen KVA" in seite

    # Nach 3 Minuten gilt das Schild als vergessen (z. B. Browser abgestuerzt)
    auftrag.kva_in_arbeit_seit = datetime.now(timezone.utc) - timedelta(minutes=10)
    session.add(auftrag)
    session.commit()
    app.dependency_overrides[hole_ki] = lambda: fake_ki_mit_vorschlag({
        "teile": [{"preisposition_id": belaege.id, "menge": 1}], "arbeit": []})
    assert tom.post(f"/auftraege/{auftrag.id}/kva", json={}).status_code == 200
    session.refresh(auftrag)
    assert auftrag.kva_in_arbeit_von_id is None   # Schild wieder abgenommen


def test_gleichzeitig_kva_erstellen_ergibt_einen_entwurf(tmp_path):
    """Echte Parallelitaet: 6 Leute druecken im selben Moment -> genau 1 Entwurf."""
    from app.datenbank import datenbank_vorbereiten, hole_session
    from app.routen_kva import BefundEingabe, KVAGibtEsSchon, kva_aus_befund_erzeugen
    from fastapi import HTTPException

    engine = create_engine(f"sqlite:///{tmp_path / 'x.db'}",
                           connect_args={"check_same_thread": False, "timeout": 30})
    datenbank_vorbereiten(engine)
    with Session(engine) as s:
        w = Werkstatt(name="W", email="w@test.de")
        s.add(w)
        s.commit()
        n = Nutzer(werkstatt_id=w.id, email="a@b.de", name="A", passwort_hash="x")
        k = Kunde(werkstatt_id=w.id, name="K")
        s.add(n)
        s.add(k)
        s.commit()
        f = Fahrzeug(werkstatt_id=w.id, kunde_id=k.id, kennzeichen="X-1", marke="VW", modell="Golf")
        s.add(f)
        s.commit()
        a = Auftrag(werkstatt_id=w.id, fahrzeug_id=f.id, befund="Bremsen")
        s.add(a)
        s.commit()
        wid, nid, aid = w.id, n.id, a.id

    ergebnisse = []

    def druecken():
        with Session(engine) as s:
            try:
                kva_aus_befund_erzeugen(aid, BefundEingabe(befund="Bremsen"), s,
                                        fake_ki_mit_vorschlag({"teile": [], "arbeit": []}),
                                        s.get(Werkstatt, wid), s.get(Nutzer, nid))
                ergebnisse.append("ok")
            except (KVAGibtEsSchon, HTTPException):
                ergebnisse.append("abgewiesen")

    faeden = [threading.Thread(target=druecken) for _ in range(6)]
    for t in faeden:
        t.start()
    for t in faeden:
        t.join()
    with Session(engine) as s:
        assert len(s.exec(select(Kostenvoranschlag)).all()) == 1
    assert ergebnisse.count("ok") == 1


def test_gesendeter_kva_sperrt_die_seite_beim_kollegen(client, session, werkstatt):
    tom = zweiter_kollege(session, werkstatt, session)
    _, kva = entwurf(client, session)
    tom.get(f"/meister/kva/{kva['id']}")               # Tom hat ihn offen
    assert client.post(f"/kva/{kva['id']}/anwesend").json()["andere"] == ["Tom"]

    client.post(f"/meister/kva/{kva['id']}/freigeben", data={"stand": str(kva["stand"])})

    info = tom.post(f"/kva/{kva['id']}/anwesend").json()
    assert info["status"] != "entwurf"
    assert info["geaendert_von"] == "meister@test.de"
    # Und falls Toms Browser doch noch etwas schickt: abgelehnt mit klarer Meldung
    pos = kva["positionen"][0]["id"]
    antwort = tom.patch(f"/kva/{kva['id']}/positionen/{pos}?stand={info['stand']}",
                        json={"menge": 9})
    assert antwort.status_code == 409
    assert "schon an den Kunden gesendet" in antwort.json()["detail"]


# --- Wer ist angemeldet, wer hat den Auftrag offen -------------------------------------------

def test_name_des_angemeldeten_steht_im_menue(client, session, werkstatt):
    tom = zweiter_kollege(session, werkstatt, session)
    assert "👤 Tom" in tom.get("/meister").text
    assert "👤 meister@test.de" in client.get("/meister").text


def test_auftrag_zeigt_wer_ihn_gerade_offen_hat(client, session, werkstatt):
    tom = zweiter_kollege(session, werkstatt, session)
    auftrag, _ = lege_auftrag_an(session)
    seite = f"/meister/auftraege/{auftrag.id}"

    tom.get(seite)                                       # Tom oeffnet den Auftrag
    text = client.get(seite).text
    assert 'id="offen-bei-namen">Tom<' in text
    assert client.post(f"/auftraege/{auftrag.id}/anwesend").json()["andere"] == ["Tom"]
    # Man sieht sich nie selbst
    assert tom.post(f"/auftraege/{auftrag.id}/anwesend").json()["andere"] == ["meister@test.de"]

    tom.post(f"/auftraege/{auftrag.id}/verlassen")       # Tom schliesst die Seite
    assert client.post(f"/auftraege/{auftrag.id}/anwesend").json()["andere"] == []


def test_auftrag_zeigt_auch_wer_den_kva_offen_hat(client, session, werkstatt):
    tom = zweiter_kollege(session, werkstatt, session)
    auftrag, kva = entwurf(client, session)
    tom.get(f"/meister/kva/{kva['id']}")                 # Tom ist im KVA, nicht auf dem Auftrag
    assert client.post(f"/auftraege/{auftrag.id}/anwesend").json()["andere"] == ["Tom"]


def test_anwesenheit_nur_in_eigener_werkstatt(client, session):
    fremd = Werkstatt(name="Andere", email="a@test.de")
    session.add(fremd)
    session.commit()
    k = Kunde(werkstatt_id=fremd.id, name="K")
    session.add(k)
    session.commit()
    f = Fahrzeug(werkstatt_id=fremd.id, kunde_id=k.id, kennzeichen="X", marke="VW", modell="Up")
    session.add(f)
    session.commit()
    a = Auftrag(werkstatt_id=fremd.id, fahrzeug_id=f.id)
    session.add(a)
    session.commit()
    assert client.post(f"/auftraege/{a.id}/anwesend").status_code == 404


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
