"""Tests fuer Papierkorb (Auftraege + KVA-Entwuerfe) und die Reiter der Auftragsliste."""

from datetime import timedelta

from sqlmodel import select

from app import papierkorb
from app.kundenlink import jetzt
from app.modelle import Auftrag, Auftragsstatus, Kostenvoranschlag, KVAPosition
from tests.test_demo_punkte import als_mitarbeiter, ki
from tests.test_kva import lege_auftrag_an


def entwurf(client, session):
    auftrag, belaege = lege_auftrag_an(session)
    ki({"teile": [{"preisposition_id": belaege.id, "menge": 1}], "arbeit": []})
    kva = client.post(f"/auftraege/{auftrag.id}/kva", json={}).json()
    return auftrag, session.get(Kostenvoranschlag, kva["id"])


# --- Auftraege ---------------------------------------------------------------------------

def test_geloeschter_auftrag_steht_im_papierkorb_und_kommt_zurueck(client, session):
    auftrag, _ = entwurf(client, session)
    seite = client.post(f"/meister/auftraege/{auftrag.id}/loeschen")
    assert "Papierkorb" in seite.text and "Rückgängig" in seite.text
    assert "OL-X 1" not in client.get("/meister").text          # nicht mehr bei "Offen"

    korb = client.get("/meister?reiter=papierkorb").text
    assert "OL-X 1" in korb and "Wiederherstellen" in korb and "endgültig gelöscht" in korb
    assert "Liegt im Papierkorb" not in korb

    seite = client.get(f"/meister/auftraege/{auftrag.id}").text
    assert "Dieser Auftrag liegt im Papierkorb" in seite
    assert "Kostenvoranschlag erstellen" not in seite              # nichts bearbeiten im Korb

    seite = client.post(f"/meister/auftraege/{auftrag.id}/wiederherstellen")
    assert "wiederhergestellt" in seite.text
    assert "OL-X 1" in client.get("/meister").text
    session.refresh(auftrag)
    assert auftrag.geloescht_am is None and auftrag.status == Auftragsstatus.KVA_ERSTELLT


def test_im_papierkorb_kein_neuer_kva(client, session):
    auftrag, belaege = lege_auftrag_an(session)
    client.post(f"/meister/auftraege/{auftrag.id}/loeschen")
    ki({"teile": [{"preisposition_id": belaege.id, "menge": 1}], "arbeit": []})
    assert client.post(f"/auftraege/{auftrag.id}/kva", json={}).status_code == 409


def test_nur_chef_loescht_endgueltig(client, session, werkstatt):
    auftrag, _ = entwurf(client, session)
    client.post(f"/meister/auftraege/{auftrag.id}/loeschen")
    tom = als_mitarbeiter(session, werkstatt)
    assert "Endgültig löschen kann nur der Chef" in tom.get("/meister?reiter=papierkorb").text
    assert tom.post(f"/meister/auftraege/{auftrag.id}/endgueltig-loeschen").status_code == 403

    seite = client.post(f"/meister/auftraege/{auftrag.id}/endgueltig-loeschen")
    assert "Endgültig gelöscht" in seite.text
    assert session.exec(select(Auftrag)).all() == []
    assert session.exec(select(KVAPosition)).all() == []
    assert session.exec(select(Kostenvoranschlag)).all() == []


def test_endgueltig_nur_aus_dem_papierkorb(client, session):
    auftrag, _ = entwurf(client, session)
    assert client.post(f"/meister/auftraege/{auftrag.id}/endgueltig-loeschen").status_code == 409
    assert session.get(Auftrag, auftrag.id) is not None


def test_nach_30_tagen_automatisch_weg(client, session, werkstatt):
    auftrag, kva = entwurf(client, session)
    client.post(f"/meister/auftraege/{auftrag.id}/loeschen")
    session.refresh(auftrag)
    # 29 Tage: bleibt
    assert papierkorb.aufraeumen(session, werkstatt.id, jetzt() + timedelta(days=29)) == 0
    # 31 Tage: weg (passiert sonst beim Oeffnen der Auftragsliste)
    assert papierkorb.aufraeumen(session, werkstatt.id, jetzt() + timedelta(days=31)) == 1
    assert session.exec(select(Auftrag)).all() == []


def test_alter_eintrag_verschwindet_beim_oeffnen_der_liste(client, session):
    auftrag, _ = entwurf(client, session)
    client.post(f"/meister/auftraege/{auftrag.id}/loeschen")
    session.refresh(auftrag)
    auftrag.geloescht_am = jetzt() - timedelta(days=31)
    session.add(auftrag)
    session.commit()
    client.get("/meister")
    assert session.exec(select(Auftrag)).all() == []


# --- KVA-Entwuerfe -----------------------------------------------------------------------

def test_entwurf_in_papierkorb_und_rueckgaengig(client, session):
    auftrag, kva = entwurf(client, session)
    seite = client.post(f"/meister/kva/{kva.id}/loeschen")
    assert "Der Entwurf liegt jetzt im Papierkorb" in seite.text
    assert f"/meister/kva/{kva.id}/wiederherstellen" in seite.text       # Rueckgaengig-Knopf
    session.refresh(auftrag)
    assert auftrag.status == Auftragsstatus.OFFEN
    assert "Kostenvoranschlag erstellen" in seite.text                  # neuer KVA moeglich

    # Im Papierkorb ist der Entwurf gesperrt
    assert client.patch(f"/kva/{kva.id}/positionen/1", json={"menge": 3}).status_code == 409
    seite = client.get(f"/meister/kva/{kva.id}").text
    assert "Dieser Entwurf liegt im Papierkorb" in seite and "An Kunden senden" not in seite
    assert "Entwurf KVA" in client.get("/meister?reiter=papierkorb").text

    seite = client.post(f"/meister/kva/{kva.id}/wiederherstellen")
    assert "Der Entwurf ist wiederhergestellt" in seite.text and "An Kunden senden" in seite.text
    session.refresh(auftrag)
    assert auftrag.status == Auftragsstatus.KVA_ERSTELLT


def test_entwurf_nicht_wiederherstellen_wenn_es_einen_neuen_gibt(client, session):
    auftrag, kva = entwurf(client, session)
    client.post(f"/meister/kva/{kva.id}/loeschen")
    neu = client.post(f"/auftraege/{auftrag.id}/kva", json={}).json()
    seite = client.post(f"/meister/kva/{kva.id}/wiederherstellen")
    assert "neueren Kostenvoranschlag" in seite.text
    session.refresh(kva)
    assert kva.geloescht_am is not None
    assert neu["id"] != kva.id


def test_ueberarbeitung_loeschen_und_wiederherstellen(client, session):
    from tests.test_ueberarbeiten import abgelehnter_kva
    alt = abgelehnter_kva(client, client, session)
    neu = client.post(f"/kva/{alt.id}/ueberarbeiten").json()
    client.post(f"/meister/kva/{neu['id']}/loeschen")
    session.refresh(alt)
    assert alt.ersetzt_durch_id is None
    client.post(f"/meister/kva/{neu['id']}/wiederherstellen")
    session.refresh(alt)
    assert alt.ersetzt_durch_id == neu["id"]
    assert session.get(Auftrag, alt.auftrag_id).status == Auftragsstatus.KVA_ERSTELLT


def test_entwurf_loeschen_laesst_storniert_stehen(client, session):
    auftrag, kva = entwurf(client, session)
    auftrag.status = Auftragsstatus.STORNIERT
    session.add(auftrag)
    session.commit()
    client.post(f"/meister/kva/{kva.id}/loeschen")
    session.refresh(auftrag)
    assert auftrag.status == Auftragsstatus.STORNIERT


def test_entwurf_endgueltig_loeschen(client, session):
    auftrag, kva = entwurf(client, session)
    client.post(f"/meister/kva/{kva.id}/loeschen")
    client.post(f"/meister/kva/{kva.id}/endgueltig-loeschen")
    assert session.exec(select(Kostenvoranschlag)).all() == []
    assert session.get(Auftrag, auftrag.id) is not None


# --- Reiter in der Auftragsliste ---------------------------------------------------------

def test_reiter_offen_erledigt_storniert(client, session, werkstatt):
    auftrag, _ = lege_auftrag_an(session)
    zweiter = Auftrag(werkstatt_id=werkstatt.id, fahrzeug_id=auftrag.fahrzeug_id,
                      status=Auftragsstatus.ABGERECHNET)
    dritter = Auftrag(werkstatt_id=werkstatt.id, fahrzeug_id=auftrag.fahrzeug_id,
                      status=Auftragsstatus.STORNIERT)
    session.add_all([zweiter, dritter])
    session.commit()

    def nummern(reiter):
        text = client.get(f"/meister?reiter={reiter}").text
        return {a.id for a in (auftrag, zweiter, dritter) if f"Auftrag {a.id} ·" in text}

    assert nummern("offen") == {auftrag.id}
    assert nummern("erledigt") == {zweiter.id}
    assert nummern("storniert") == {dritter.id}
    seite = " ".join(client.get("/meister").text.split())  # Leerzeichen/Umbrueche egal
    assert 'aria-current="page">Offen <span class="anzahl">1</span>' in seite
    assert 'Storniert <span class="anzahl">1</span>' in seite
