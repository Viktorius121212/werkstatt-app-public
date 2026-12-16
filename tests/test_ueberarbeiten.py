"""Tests: KVA ueberarbeiten (Version 2) und Hinweis bei neuer Kundenantwort."""

from app import email_versand
from app.modelle import Auftrag, Auftragsstatus, Kostenvoranschlag, KVAPosition
from tests.test_kundenlink import FakeSMTP, freigegebener_kva


def abgelehnter_kva(client, kunden_browser, session, nachricht="doppelt abgerechnet"):
    kva = freigegebener_kva(client, session)
    kunden_browser.post(f"/k/{kva.kunden_token}/ablehnen", data={"nachricht": nachricht})
    session.refresh(kva)
    return kva


def test_abgelehnten_kva_ueberarbeiten(client, session):
    alt = abgelehnter_kva(client, client, session)
    alter_link = f"/k/{alt.kunden_token}"

    seite = client.get(f"/meister/kva/{alt.id}").text
    assert "Überarbeiten" in seite

    neu_seite = client.post(f"/meister/kva/{alt.id}/ueberarbeiten")
    assert "(Version 2)" in neu_seite.text
    assert "doppelt abgerechnet" in neu_seite.text      # Nachricht des Kunden bleibt sichtbar
    assert "freigeben-formular" in neu_seite.text       # wieder bearbeitbar

    session.refresh(alt)
    neu = session.get(Kostenvoranschlag, alt.ersetzt_durch_id)
    assert neu.version == 2 and neu.vorgaenger_id == alt.id
    assert neu.status.value == "entwurf" and neu.kunden_token is None
    # Positionen wurden kopiert
    alt_pos = session.exec(KVAPosition.__table__.select().where(KVAPosition.kva_id == alt.id)).all()
    neu_pos = session.exec(KVAPosition.__table__.select().where(KVAPosition.kva_id == neu.id)).all()
    assert [p.bezeichnung for p in neu_pos] == [p.bezeichnung for p in alt_pos]
    assert session.get(Auftrag, alt.auftrag_id).status == Auftragsstatus.KVA_ERSTELLT

    # Alter Link: zeigt "ersetzt", Freigeben geht nicht mehr
    kunde_alt = client.get(alter_link).text
    assert "durch eine neue Version ersetzt" in kunde_alt
    assert "/annehmen" not in kunde_alt
    assert client.post(f"{alter_link}/annehmen").status_code == 409

    # Neue Version freigeben -> neuer Link, Kunde kann zustimmen
    token = client.post(f"/kva/{neu.id}/freigeben").json()["kunden_token"]
    assert token != alt.kunden_token
    assert "(überarbeitet)" in client.get(f"/k/{token}").text
    client.post(f"/k/{token}/annehmen")
    session.refresh(neu)
    assert neu.kunde_entscheidung.value == "angenommen"


def test_ohne_antwort_bleibt_gesperrt(client, session):
    """Solange der Kunde nicht geantwortet hat, gibt es kein Ueberarbeiten."""
    kva = freigegebener_kva(client, session)
    seite = client.get(f"/meister/kva/{kva.id}").text
    assert "Überarbeiten" not in seite
    assert "Bis der Kunde antwortet, ist der KVA gesperrt" in seite
    assert client.post(f"/kva/{kva.id}/ueberarbeiten").status_code == 409


def test_nach_zustimmung_nicht_mehr_ueberarbeitbar(client, session):
    kva = freigegebener_kva(client, session)
    client.post(f"/k/{kva.kunden_token}/annehmen")
    assert "Überarbeiten" not in client.get(f"/meister/kva/{kva.id}").text
    assert client.post(f"/kva/{kva.id}/ueberarbeiten").status_code == 409


def test_nur_einmal_ueberarbeiten_pro_version(client, session):
    kva = abgelehnter_kva(client, client, session)
    client.post(f"/kva/{kva.id}/ueberarbeiten")
    assert client.post(f"/kva/{kva.id}/ueberarbeiten").status_code == 409


def test_entwurf_braucht_kein_ueberarbeiten(client, session):
    from tests.test_kva import lege_auftrag_an
    from app.ki import hole_ki
    from app.main import app
    from tests.test_kva import fake_ki_mit_vorschlag
    auftrag, _ = lege_auftrag_an(session)
    app.dependency_overrides[hole_ki] = lambda: fake_ki_mit_vorschlag({"teile": [], "arbeit": []})
    kva_id = client.post(f"/auftraege/{auftrag.id}/kva", json={}).json()["id"]
    assert client.post(f"/kva/{kva_id}/ueberarbeiten").status_code == 409


def test_hinweis_bei_neuer_kundenantwort(client, session):
    kva = freigegebener_kva(client, session)
    assert "neue Kundenantwort" not in client.get("/meister").text

    client.post(f"/k/{kva.kunden_token}/ablehnen", data={"nachricht": "zu teuer"})
    liste = client.get("/meister").text
    assert "1 neue Kundenantwort" in liste
    assert 'class="zaehler">1<' in liste
    assert "🔔 Neue Kundenantwort" in liste

    # Meister oeffnet den KVA -> Hinweis verschwindet
    seite = client.get(f"/meister/kva/{kva.id}").text
    assert "neue Kundenantwort" not in seite
    assert "neue Kundenantwort" not in client.get("/meister").text


def test_telefonisch_ist_keine_neue_antwort(client, session):
    kva = freigegebener_kva(client, session)
    client.post(f"/meister/kva/{kva.id}/telefonisch", data={"entscheidung": "angenommen"})
    assert "neue Kundenantwort" not in client.get("/meister").text


def test_email_an_werkstatt_bei_antwort(client, session, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_ABSENDER", "kva@zorion.tech")
    monkeypatch.setattr(email_versand.smtplib, "SMTP", FakeSMTP)
    FakeSMTP.gesendet = []

    kva = freigegebener_kva(client, session)
    client.post(f"/k/{kva.kunden_token}/ablehnen", data={"nachricht": "doppelt abgerechnet"})

    mail = FakeSMTP.gesendet[0]
    assert mail["To"] == "t@example.com"            # E-Mail der Werkstatt
    assert "abgelehnt" in mail["Subject"]
    assert "doppelt abgerechnet" in mail.get_content()
    assert f"/meister/kva/{kva.id}" in mail.get_content()


def test_ohne_smtp_keine_email_aber_kein_fehler(client, session):
    kva = freigegebener_kva(client, session)
    antwort = client.post(f"/k/{kva.kunden_token}/annehmen")
    assert antwort.status_code == 200


def test_texte_passen_zum_schritt(client, session):
    """Jeder Schritt sagt klar, was los ist - keine widerspruechlichen Hinweise."""
    from app.ki import hole_ki
    from app.main import app
    from tests.test_kva import lege_auftrag_an
    from tests.test_oberflaeche import fake_ki_ohne_ki

    auftrag, _ = lege_auftrag_an(session)
    app.dependency_overrides[hole_ki] = lambda: fake_ki_ohne_ki
    entwurf = client.post(f"/meister/auftraege/{auftrag.id}/kva", data={"befund": "x"})
    kva_id = str(entwurf.url).rstrip("/").split("/")[-1]
    assert "Entwurf" in entwurf.text and "An Kunden senden" in entwurf.text
    assert "ohne KI-Unterstützung" in entwurf.text

    gesendet = client.post(f"/meister/kva/{kva_id}/freigeben")
    assert "wartet auf Antwort" in gesendet.text
    assert "ohne KI-Unterstützung" not in gesendet.text   # nur im Entwurf wichtig
    assert "Überarbeiten" not in gesendet.text
    assert session.get(Auftrag, auftrag.id).status == Auftragsstatus.GESENDET

    # Auftragsseite: kein zweiter "KVA erstellen"-Knopf mehr, nur aufklappbar
    seite = client.get(f"/meister/auftraege/{auftrag.id}").text
    assert ">Kostenvoranschlag erstellen<" not in seite
    assert "Weiteren KVA erstellen" in seite
