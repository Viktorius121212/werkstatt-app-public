"""Tests fuer die Punkte vor der Demo: Rollen, AW, Artikelnummern, "Preis fehlt",
KVA-PDF, Loeschen/Stornieren, "Nochmal mit KI", Fehlerprotokoll, Live-Zustand, Aussehen."""

import base64
import re
import sqlite3
import zlib

from fastapi.testclient import TestClient
from sqlmodel import create_engine, select

from app import fehlerprotokoll
from app.datenbank import datenbank_vorbereiten
from app.ki import erstelle_vorschlag, hole_ki
from app.main import app
from app.modelle import (Auftrag, Auftragsstatus, Fahrzeug, Fehlerbericht, Kostenvoranschlag,
                         KVAPosition, Nutzer, Preisposition, Werkstatt)
from app.sicherheit import passwort_hashen
from tests.test_kva import fake_ki_mit_vorschlag, lege_auftrag_an


def pdf_text(pdf: bytes) -> str:
    """Text aus dem PDF holen (reportlab packt die Seiten mit ASCII85 + zlib zusammen)."""
    text = pdf.decode("latin-1")
    for strom in re.findall(rb"stream\r?\n(.*?)\s*endstream", pdf, re.S):
        try:
            if strom.rstrip().endswith(b"~>"):
                strom = base64.a85decode(strom.rstrip()[:-2])
            text += zlib.decompress(strom).decode("latin-1")
        except (ValueError, zlib.error):
            pass
    return text


def als_mitarbeiter(session, werkstatt):
    session.add(Nutzer(werkstatt_id=werkstatt.id, email="tom@test.de", name="Tom",
                       passwort_hash=passwort_hashen("geheim123")))  # Standard-Rolle: mitarbeiter
    session.commit()
    tom = TestClient(app)
    tom.post("/login", data={"email": "tom@test.de", "passwort": "geheim123"})
    return tom


def ki(vorschlag):
    app.dependency_overrides[hole_ki] = lambda: fake_ki_mit_vorschlag(vorschlag)


# --- 3) Rollen -------------------------------------------------------------------------

def test_mitarbeiter_darf_preisliste_und_einstellungen_nur_ansehen(client, session, werkstatt):
    tom = als_mitarbeiter(session, werkstatt)
    seite = tom.get("/meister/preisliste")
    assert seite.status_code == 200 and "kann nur der Chef ändern" in seite.text
    assert tom.post("/meister/preisliste", data={"bezeichnung": "X", "preis": "1"}).status_code == 403
    assert "kann nur der Chef ändern" in tom.get("/meister/einstellungen").text
    antwort = tom.post("/meister/einstellungen", data={"name": "Gehackt", "email": "a@b.de",
                                                       "stundensatz": "1"})
    assert antwort.status_code == 403
    assert "Das darf nur der Chef ändern." in antwort.text  # freundliche Seite, kein JSON
    session.refresh(werkstatt)
    assert werkstatt.name == "Testwerkstatt"


def test_chef_darf_preisliste_aendern(client, session, werkstatt):
    client.post("/meister/preisliste", data={"bezeichnung": "Zündkerze", "preis": "12,90",
                                             "artikelnummer": "0 242 236 565"})
    preis = session.exec(select(Preisposition).where(Preisposition.bezeichnung == "Zündkerze")).one()
    assert preis.preis_cent == 1290 and preis.artikelnummer == "0 242 236 565"


def test_jeder_darf_sein_aussehen_waehlen(client, session, werkstatt):
    tom = als_mitarbeiter(session, werkstatt)
    tom.post("/meister/aussehen", data={"aussehen": "carbon"})
    assert 'data-aussehen="carbon"' in tom.get("/meister").text
    assert 'data-aussehen="werkhalle"' in client.get("/meister").text  # Hans hat nichts geaendert
    tom.post("/meister/aussehen", data={"aussehen": "auto"})
    assert 'data-aussehen="auto"' in tom.get("/meister").text


# --- 4) Arbeitswerte und 5) Artikelnummern ---------------------------------------------

def test_arbeitszeit_in_aw(client, session, werkstatt):
    client.post("/meister/einstellungen", data={
        "name": "Testwerkstatt", "email": "t@example.com", "stundensatz": "100",
        "aw_preis": "15,82", "aw_pro_stunde": "12", "arbeitseinheit": "AW"})
    session.refresh(werkstatt)
    assert werkstatt.aw_preis_cent == 1582 and werkstatt.arbeitseinheit == "AW"
    auftrag, belaege = lege_auftrag_an(session)
    belaege.artikelnummer = "0 986 494 712"
    session.add(belaege)
    session.commit()
    ki({"teile": [{"preisposition_id": belaege.id, "menge": 1}],
        "arbeit": [{"bezeichnung": "Beläge wechseln", "stunden": 0.5}]})
    kva = client.post(f"/auftraege/{auftrag.id}/kva", json={}).json()
    teil, arbeit = kva["positionen"]
    assert teil["artikelnummer"] == "0 986 494 712"
    assert (arbeit["menge"], arbeit["einheit"], arbeit["einzelpreis_cent"]) == (6, "AW", 1582)
    assert kva["netto_cent"] == 5500 + 6 * 1582


def test_aw_ohne_preis_wird_abgelehnt(client, session, werkstatt):
    antwort = client.post("/meister/einstellungen", data={
        "name": "Testwerkstatt", "email": "t@example.com", "stundensatz": "100",
        "aw_preis": "", "arbeitseinheit": "AW"})
    assert antwort.status_code == 400 and "Preis pro AW" in antwort.text


# --- 15) Preis fehlt ------------------------------------------------------------------

def test_teil_nicht_in_preisliste_wird_preis_fehlt(client, session):
    auftrag, belaege = lege_auftrag_an(session)
    ki({"teile": [{"preisposition_id": belaege.id, "menge": 1}],
        "arbeit": [], "fehlt": [{"bezeichnung": "Spurstangenkopf links", "art": "teil"}]})
    kva = client.post(f"/auftraege/{auftrag.id}/kva", json={}).json()
    fehlt = [p for p in kva["positionen"] if p["preis_fehlt"]]
    assert [p["bezeichnung"] for p in fehlt] == ["Spurstangenkopf links"]
    assert fehlt[0]["einzelpreis_cent"] == 0

    seite = client.get(f"/meister/kva/{kva['id']}").text
    assert "Preis fehlt, bitte ergänzen" in seite and "fehlt noch der Preis" in seite

    # Senden geht erst, wenn der Preis eingetragen ist
    assert client.post(f"/kva/{kva['id']}/freigeben").status_code == 409
    client.patch(f"/kva/{kva['id']}/positionen/{fehlt[0]['id']}", json={"einzelpreis_cent": 3990})
    assert session.get(KVAPosition, fehlt[0]["id"]).preis_fehlt is False
    assert client.post(f"/kva/{kva['id']}/freigeben").status_code == 200


def test_unbekannte_id_mit_namen_wird_preis_fehlt(client, session):
    auftrag, _ = lege_auftrag_an(session)
    ki({"teile": [{"preisposition_id": 999, "bezeichnung": "Kupplungssatz", "menge": 1}],
        "arbeit": []})
    kva = client.post(f"/auftraege/{auftrag.id}/kva", json={}).json()
    assert [(p["bezeichnung"], p["preis_fehlt"]) for p in kva["positionen"]] == [("Kupplungssatz", True)]


# --- 6) FIN/Erstzulassung, 7) Adresse, 8) Texte, 9) Es bediente Sie: das KVA-PDF ----------

def test_kva_pdf_hat_alle_angaben(client, session, werkstatt):
    hans = session.exec(select(Nutzer)).first()
    hans.name = "Hans"
    session.add(hans)
    session.commit()
    client.post("/meister/auftraege/neu", data={
        "kennzeichen": "VER-AB 12", "marke": "Volvo", "modell": "C70",
        "fin": "YV1AAAAAAAA000001", "erstzulassung": "2011-12-15", "km_stand": "168250",
        "kunde_name": "Max Mustermann", "kunde_strasse": "Musterstraße 44", "kunde_plz": "12345",
        "kunde_ort": "Musterstadt", "befund": "Rücklicht rechts kaputt"})
    auftrag = session.exec(select(Auftrag)).one()
    assert session.get(Fahrzeug, auftrag.fahrzeug_id).erstzulassung.isoformat() == "2011-12-15"
    session.add(Preisposition(werkstatt_id=werkstatt.id, bezeichnung="Rückleuchte rechts",
                              preis_cent=42824, artikelnummer="31299415"))
    session.commit()
    preis = session.exec(select(Preisposition)).one()
    ki({"teile": [{"preisposition_id": preis.id, "menge": 1}], "arbeit": []})
    kva = client.post(f"/auftraege/{auftrag.id}/kva", json={}).json()

    antwort = client.get(f"/meister/kva/{kva['id']}.pdf")
    assert antwort.headers["content-type"] == "application/pdf"
    text = pdf_text(antwort.content)
    for erwartet in ["Kostenvoranschlag Nr. KV-", "YV1AAAAAAAA000001", "15.12.2011", "168.250",
                     "Musterstra", "12345 Musterstadt", "31299415", "Es bediente Sie: Hans",
                     "14 Tage nach Erstellung", "Demontage", "Gesch"]:
        assert erwartet in text, erwartet

    # Der Kunde kann das PDF ueber seinen Link holen (erst nach dem Senden)
    client.post(f"/kva/{kva['id']}/freigeben")
    token = session.get(Kostenvoranschlag, kva["id"]).kunden_token
    kunde = TestClient(app)
    assert kunde.get(f"/k/{token}/kostenvoranschlag.pdf").status_code == 200


def test_rechnung_pdf_hat_es_bediente_sie(client, session, werkstatt):
    from tests.test_rechnung import angenommener_kva, stammdaten_eintragen
    kva = angenommener_kva(client, session)
    stammdaten_eintragen(session, kva)
    auftrag = session.get(Auftrag, kva.auftrag_id)
    hans = session.exec(select(Nutzer)).first()
    hans.name = "Hans"
    auftrag.zustaendig_id = hans.id
    session.add_all([hans, auftrag])
    session.commit()
    client.post(f"/meister/kva/{kva.id}/rechnung", data={"leistungsdatum": "2026-12-16"})
    from app.modelle import Rechnung
    rechnung = session.exec(select(Rechnung)).one()
    text = pdf_text(rechnung.pdf)
    assert "Es bediente Sie: Hans" in text and "gute Fahrt" in text


# --- 13) Loeschen und Stornieren ---------------------------------------------------------

def test_entwurf_loeschen(client, session):
    auftrag, belaege = lege_auftrag_an(session)
    ki({"teile": [{"preisposition_id": belaege.id, "menge": 1}], "arbeit": []})
    kva = client.post(f"/auftraege/{auftrag.id}/kva", json={}).json()
    seite = client.post(f"/meister/kva/{kva['id']}/loeschen")
    assert "Der Entwurf liegt jetzt im Papierkorb" in seite.text
    geloescht = session.get(Kostenvoranschlag, kva["id"])
    session.refresh(geloescht)
    assert geloescht.geloescht_am is not None
    session.refresh(auftrag)
    assert auftrag.status == Auftragsstatus.OFFEN


def test_ueberarbeitung_loeschen_stellt_alten_kva_wieder_her(client, session):
    from tests.test_ueberarbeiten import abgelehnter_kva
    alt = abgelehnter_kva(client, client, session)
    neu = client.post(f"/kva/{alt.id}/ueberarbeiten").json()
    client.post(f"/meister/kva/{neu['id']}/loeschen")
    session.refresh(alt)
    assert alt.ersetzt_durch_id is None
    assert session.get(Auftrag, alt.auftrag_id).status == Auftragsstatus.ABGELEHNT


def test_gesendeten_kva_kann_man_nicht_loeschen(client, session):
    auftrag, belaege = lege_auftrag_an(session)
    ki({"teile": [{"preisposition_id": belaege.id, "menge": 1}], "arbeit": []})
    kva = client.post(f"/auftraege/{auftrag.id}/kva", json={}).json()
    client.post(f"/kva/{kva['id']}/freigeben")
    seite = client.post(f"/meister/kva/{kva['id']}/loeschen")
    assert "können nicht gelöscht werden" in seite.text
    assert session.get(Kostenvoranschlag, kva["id"]) is not None


def test_auftrag_loeschen_solange_nichts_gesendet(client, session):
    auftrag, belaege = lege_auftrag_an(session)
    ki({"teile": [{"preisposition_id": belaege.id, "menge": 1}], "arbeit": []})
    client.post(f"/auftraege/{auftrag.id}/kva", json={})
    assert "Auftrag löschen" in client.get(f"/meister/auftraege/{auftrag.id}").text
    seite = client.post(f"/meister/auftraege/{auftrag.id}/loeschen")
    assert "Der Auftrag liegt jetzt im Papierkorb" in seite.text
    session.refresh(auftrag)
    assert auftrag.geloescht_am is not None
    assert session.exec(select(KVAPosition)).all() != []  # erst nach 30 Tagen wirklich weg


def test_nach_senden_nur_stornieren(client, session):
    auftrag, belaege = lege_auftrag_an(session)
    ki({"teile": [{"preisposition_id": belaege.id, "menge": 1}], "arbeit": []})
    kva = client.post(f"/auftraege/{auftrag.id}/kva", json={}).json()
    client.post(f"/kva/{kva['id']}/freigeben")
    seite = client.get(f"/meister/auftraege/{auftrag.id}").text
    assert "Auftrag stornieren" in seite and "Auftrag löschen" not in seite
    assert "nicht mehr gelöscht" in client.post(f"/meister/auftraege/{auftrag.id}/loeschen").text

    client.post(f"/meister/auftraege/{auftrag.id}/stornieren")
    session.refresh(auftrag)
    assert auftrag.status == Auftragsstatus.STORNIERT
    # Der Kunde sieht "storniert" und kann nicht mehr zustimmen
    token = session.get(Kostenvoranschlag, kva["id"]).kunden_token
    kunde = TestClient(app)
    assert "storniert" in kunde.get(f"/k/{token}").text
    antwort = kunde.post(f"/k/{token}/annehmen")
    assert antwort.status_code == 409 and "storniert" in antwort.text
    assert session.get(Kostenvoranschlag, kva["id"]).kunde_entscheidung is None


# --- 11) Nochmal mit KI, 12) Fehler nur intern ------------------------------------------

def test_nochmal_mit_ki(client, session):
    auftrag, belaege = lege_auftrag_an(session)
    app.dependency_overrides[hole_ki] = lambda: (lambda befund, liste: ({"teile": [], "arbeit": [
        {"bezeichnung": "Arbeitszeit laut Befund", "stunden": 1}]}, "ohne_ki"))
    kva = client.post(f"/auftraege/{auftrag.id}/kva", json={}).json()
    seite = client.get(f"/meister/kva/{kva['id']}").text
    assert "Vorschlag ohne KI-Unterstützung erstellt" in seite and "Nochmal mit KI erstellen" in seite
    assert "nicht erreichbar" not in seite  # nichts Technisches

    # KI immer noch weg: alles bleibt, freundliche Meldung
    seite = client.post(f"/meister/kva/{kva['id']}/neu-mit-ki").text
    assert "gerade nicht verfügbar" in seite
    assert len(session.exec(select(KVAPosition)).all()) == 1

    # KI ist wieder da: Zeilen werden ersetzt
    ki({"teile": [{"preisposition_id": belaege.id, "menge": 1}],
        "arbeit": [{"bezeichnung": "Beläge wechseln", "stunden": 1}]})
    seite = client.post(f"/meister/kva/{kva['id']}/neu-mit-ki").text
    assert "Vorschlag wurde neu erstellt" in seite
    neu = client.get(f"/kva/{kva['id']}").json()
    assert neu["quelle"] == "ki"
    assert sorted(p["bezeichnung"] for p in neu["positionen"]) == ["Beläge wechseln", "Bremsbeläge vorne"]


def test_ki_fehler_landet_im_fehlerprotokoll(client, session, monkeypatch):
    def kaputt(befund, preisliste):
        raise TimeoutError("Bionic antwortet nicht")
    monkeypatch.setattr("app.ki.KI_AKTIV", True)
    monkeypatch.setattr("app.ki.frage_ki", kaputt)
    app.dependency_overrides[hole_ki] = lambda: erstelle_vorschlag
    auftrag, _ = lege_auftrag_an(session)
    kva = client.post(f"/auftraege/{auftrag.id}/kva", json={}).json()
    assert kva["quelle"] == "ohne_ki"
    bericht = session.exec(select(Fehlerbericht)).one()
    assert bericht.ort == "KI" and "Bionic antwortet nicht" in bericht.meldung
    # Die Werkstatt sieht davon nichts
    assert "Bionic" not in client.get(f"/meister/kva/{kva['id']}").text


def test_fehlerprotokoll_nur_fuer_betreiber(client, session, werkstatt):
    fehlerprotokoll.melden(session, "Test", "Etwas ging schief", werkstatt_id=werkstatt.id)
    assert client.get("/meister/einstellungen").status_code == 200
    seite = client.get("/betreiber/fehler")
    assert seite.status_code == 404 and "Etwas ging schief" not in seite.text
    assert "Fehlerprotokoll" not in client.get("/meister").text

    chef = session.exec(select(Nutzer)).first()
    chef.betreiber = True
    session.add(chef)
    session.commit()
    seite = client.get("/betreiber/fehler")
    assert seite.status_code == 200 and "Etwas ging schief" in seite.text
    assert "Fehlerprotokoll" in client.get("/meister").text
    # Betreiber taucht nicht bei "Zustaendig" auf
    assert f'value="{chef.id}"' not in client.get("/meister/auftraege/neu").text


def test_programmfehler_zeigt_freundliche_seite(session, werkstatt, monkeypatch):
    from app import routen_oberflaeche
    from app.datenbank import hole_session
    app.dependency_overrides[hole_session] = lambda: session
    browser = TestClient(app, raise_server_exceptions=False)
    browser.post("/login", data={"email": "meister@test.de", "passwort": "geheim123"})

    def kaputt(*args, **kwargs):
        raise ZeroDivisionError("division by zero")
    monkeypatch.setattr(routen_oberflaeche, "liste_zustand", kaputt)
    try:
        seite = browser.get("/meister")
        assert seite.status_code == 500
        assert "Da ist leider etwas schiefgelaufen" in seite.text
        assert "ZeroDivisionError" not in seite.text and "Traceback" not in seite.text
        bericht = session.exec(select(Fehlerbericht)).one()
        assert bericht.ort == "GET /meister" and "ZeroDivisionError" in bericht.details
    finally:
        app.dependency_overrides.clear()


# --- 2) Live-Aktualisierung --------------------------------------------------------------

def test_zustand_aendert_sich_wenn_kollege_sendet(client, session, werkstatt):
    auftrag, belaege = lege_auftrag_an(session)
    ki({"teile": [{"preisposition_id": belaege.id, "menge": 1}], "arbeit": []})
    kva = client.post(f"/auftraege/{auftrag.id}/kva", json={}).json()
    vorher = client.get(f"/meister/auftraege/{auftrag.id}/zustand").json()["zustand"]
    liste_vorher = client.get("/meister/zustand").json()["zustand"]
    assert f'data-zustand="{vorher}"' in client.get(f"/meister/auftraege/{auftrag.id}").text

    tom = als_mitarbeiter(session, werkstatt)
    tom.post(f"/kva/{kva['id']}/freigeben")
    nachher = client.get(f"/meister/auftraege/{auftrag.id}/zustand").json()["zustand"]
    assert nachher != vorher
    assert client.get("/meister/zustand").json()["zustand"] != liste_vorher


# --- 10) Mikrofon, 14) Ladetext ----------------------------------------------------------

def test_befund_hat_mikrofon_und_ladetext(client, session):
    auftrag, _ = lege_auftrag_an(session)
    seite = client.get(f"/meister/auftraege/{auftrag.id}").text
    assert 'class="mikro"' in seite and "Befund diktieren" in seite
    assert 'data-lade-text="Kostenvoranschlag wird erstellt …"' in seite
    assert "KI denkt nach" not in seite
    assert 'class="mikro"' in client.get("/meister/auftraege/neu").text
    js = client.get("/static/app.js").text
    assert 'lang = "de-DE"' in js and "webkitSpeechRecognition" in js


# --- Migration: bestehende Daten bleiben, erster Nutzer wird Chef ------------------------

def test_migration_macht_ersten_nutzer_zum_chef(tmp_path):
    from alembic import command
    from app.datenbank import alembic_einstellungen
    engine = create_engine(f"sqlite:///{tmp_path / 'alt.db'}")
    einstellungen = alembic_einstellungen()
    with engine.begin() as v:
        einstellungen.attributes["verbindung"] = v
        command.upgrade(einstellungen, "0002")
    roh = sqlite3.connect(tmp_path / "alt.db")
    roh.execute("INSERT INTO werkstatt (id, name, email, stundensatz_cent, erstellt_am, "
                "zahlungsziel_tage, naechste_rechnungsnummer) VALUES (1, 'W', 'w@x.de', 9500, "
                "'2026-12-15 10:00:00', 14, 1)")
    for nid, mail in [(1, "hans@x.de"), (2, "tom@x.de")]:
        roh.execute("INSERT INTO nutzer (id, werkstatt_id, email, name, passwort_hash, aktiv, "
                    "erstellt_am) VALUES (?, 1, ?, '', 'x', 1, '2026-12-15 10:00:00')", (nid, mail))
    roh.commit()
    roh.close()

    datenbank_vorbereiten(engine)
    roh = sqlite3.connect(tmp_path / "alt.db")
    assert roh.execute("SELECT email, rolle, aussehen FROM nutzer ORDER BY id").fetchall() == [
        ("hans@x.de", "chef", "werkhalle"), ("tom@x.de", "mitarbeiter", "werkhalle")]
    assert roh.execute("SELECT aw_pro_stunde, kva_gueltig_tage FROM werkstatt").fetchone() == (12, 14)
