"""Tests fuer Baustein 6: Login, Schutz der Seiten, Trennung der Werkstaetten."""

from datetime import date

from app.ki import hole_ki
from app.main import app
from app.modelle import (Auftrag, Fahrzeug, Kostenvoranschlag, Kunde, Nutzer, Rechnung,
                         Sitzung, Werkstatt)
from app.sicherheit import passwort_hashen, passwort_pruefen
from tests.conftest import TEST_EMAIL, TEST_PASSWORT
from tests.test_kundenlink import freigegebener_kva
from tests.test_kva import fake_ki_mit_vorschlag


def test_passwort_wird_nur_als_hash_gespeichert():
    gespeichert = passwort_hashen("geheim123")
    assert "geheim123" not in gespeichert
    assert passwort_pruefen("geheim123", gespeichert)
    assert not passwort_pruefen("falsch", gespeichert)
    assert passwort_hashen("geheim123") != gespeichert   # anderes Salz


def test_ohne_login_keine_meister_seiten(anonym, werkstatt):
    antwort = anonym.get("/meister", follow_redirects=False)
    assert antwort.status_code == 303
    assert antwort.headers["location"].startswith("/login")
    # API antwortet mit 401
    assert anonym.get("/kva/1").status_code == 401
    assert anonym.post("/auftraege/1/kva", json={}).status_code == 401
    assert anonym.get("/meister/rechnungen/1.pdf", follow_redirects=False).status_code == 303


def test_falsches_passwort(anonym, werkstatt):
    antwort = anonym.post("/login", data={"email": TEST_EMAIL, "passwort": "falsch"})
    assert "E-Mail oder Passwort stimmt nicht" in antwort.text
    assert "sitzung" not in anonym.cookies


def test_login_leitet_zur_gewuenschten_seite(anonym, werkstatt):
    antwort = anonym.post("/login", data={"email": "MEISTER@test.de ", "passwort": TEST_PASSWORT,
                                          "weiter": "/meister/preisliste"})
    assert str(antwort.url).endswith("/meister/preisliste")
    # fremde Webseiten als Ziel werden ignoriert
    anonym.post("/abmelden")
    antwort = anonym.post("/login", data={"email": TEST_EMAIL, "passwort": TEST_PASSWORT,
                                          "weiter": "//boese.de"}, follow_redirects=False)
    assert antwort.headers["location"] == "/meister"


def test_cookie_ist_httponly(anonym, werkstatt):
    antwort = anonym.post("/login", data={"email": TEST_EMAIL, "passwort": TEST_PASSWORT},
                          follow_redirects=False)
    cookie = antwort.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=lax" in cookie


def test_abmelden(client, session):
    assert client.get("/meister").status_code == 200
    client.post("/abmelden")
    assert session.exec(Sitzung.__table__.select()).first() is None
    assert "/login" in str(client.get("/meister").url)


def test_inaktiver_nutzer_kommt_nicht_rein(client, session):
    nutzer = session.exec(Nutzer.__table__.select()).first()
    eintrag = session.get(Nutzer, nutzer.id)
    eintrag.aktiv = False
    session.add(eintrag)
    session.commit()
    assert "/login" in str(client.get("/meister").url)


def fremde_werkstatt_mit_daten(session):
    """Werkstatt B mit Auftrag, KVA und Rechnung. Wir sind als Werkstatt A angemeldet."""
    b = Werkstatt(name="Fremde Werkstatt", email="b@example.com")
    session.add(b)
    session.commit()
    kunde = Kunde(werkstatt_id=b.id, name="Geheimer Kunde")
    session.add(kunde)
    session.commit()
    auto = Fahrzeug(werkstatt_id=b.id, kunde_id=kunde.id, kennzeichen="B-GEHEIM 1",
                    marke="Audi", modell="A4")
    session.add(auto)
    session.commit()
    auftrag = Auftrag(werkstatt_id=b.id, fahrzeug_id=auto.id, befund="geheim")
    session.add(auftrag)
    session.commit()
    kva = Kostenvoranschlag(werkstatt_id=b.id, auftrag_id=auftrag.id)
    session.add(kva)
    session.commit()
    rechnung = Rechnung(werkstatt_id=b.id, auftrag_id=auftrag.id, kva_id=kva.id, nummer=1,
                        rechnungsnummer="RE-00001", rechnungsdatum=date(2026, 12, 1),
                        leistungsdatum=date(2026, 12, 1), kunde_name="Geheimer Kunde",
                        netto_cent=100, mwst_prozent=19, mwst_cent=19, brutto_cent=119,
                        pdf=b"%PDF geheim")
    session.add(rechnung)
    session.commit()
    return auftrag, kva, rechnung


def test_werkstaetten_sind_streng_getrennt(client, session):
    auftrag, kva, rechnung = fremde_werkstatt_mit_daten(session)
    app.dependency_overrides[hole_ki] = lambda: fake_ki_mit_vorschlag({"teile": [], "arbeit": []})

    assert "B-GEHEIM 1" not in client.get("/meister").text
    assert client.get(f"/meister/auftraege/{auftrag.id}").status_code == 404
    assert client.get(f"/meister/kva/{kva.id}").status_code == 404
    assert client.get(f"/kva/{kva.id}").status_code == 404
    assert client.post(f"/kva/{kva.id}/freigeben").status_code == 404
    assert client.post(f"/kva/{kva.id}/positionen",
                       json={"bezeichnung": "x", "einzelpreis_cent": 1}).status_code == 404
    assert client.post(f"/auftraege/{auftrag.id}/kva", json={}).status_code == 404
    assert client.get(f"/meister/rechnungen/{rechnung.id}.pdf").status_code == 404
    assert client.get(f"/meister/rechnungen/{rechnung.id}").status_code == 404
    assert "RE-00001" not in client.get("/meister/rechnungen").text
    assert client.post(f"/meister/auftraege/{auftrag.id}/daten",
                       data={"kennzeichen": "X", "kunde_name": "X"}).status_code == 404


def test_kundenlink_geht_ohne_login(client, anonym, session):
    kva = freigegebener_kva(client, session)
    client.post("/abmelden")
    assert anonym.get(f"/k/{kva.kunden_token}").status_code == 200


def test_verwaltung_legt_nutzer_an_und_verhindert_doppelte(session, werkstatt):
    import pytest

    from app.verwaltung import nutzer_anlegen
    nutzer_anlegen(session, werkstatt.id, "Neu@Test.de", "passwort1")
    assert session.exec(Nutzer.__table__.select().where(Nutzer.email == "neu@test.de")).first()
    with pytest.raises(ValueError):
        nutzer_anlegen(session, werkstatt.id, "neu@test.de", "passwort2")
