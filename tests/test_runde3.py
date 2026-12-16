"""Tests fuer Runde 3 vor der Demo:
Recht "darf Rechnungen erstellen", Kennzeichen + Land, Aus Preisliste waehlen,
Preise neu zuordnen, leere neue Zeilen, Senden mit Auswahl, Freigabe-Nachweis."""

from sqlmodel import select

from app import email_versand
from app.kennzeichen import kennzeichen_schoen
from app.modelle import (Auftrag, Fahrzeug, Kostenvoranschlag, Kunde, KVAPosition, KVAProtokoll,
                         KVAStatus, Nutzer, Preisposition, Rechnung)
from tests.test_demo_punkte import als_mitarbeiter, ki, pdf_text
from tests.test_kundenlink import FakeSMTP
from tests.test_kva import lege_auftrag_an
from tests.test_rechnung import angenommener_kva, stammdaten_eintragen


def entwurf(client, session, vorschlag=None):
    """Auftrag mit KVA-Entwurf (Bremsbelaege aus der Preisliste). Gibt (kva_json, belaege)."""
    auftrag, belaege = lege_auftrag_an(session)
    ki(vorschlag or {"teile": [{"preisposition_id": belaege.id, "menge": 1}], "arbeit": []})
    return client.post(f"/auftraege/{auftrag.id}/kva", json={}).json(), belaege


def protokoll(session, kva_id):
    return [e.was for e in session.exec(select(KVAProtokoll).where(KVAProtokoll.kva_id == kva_id)
                                        .order_by(KVAProtokoll.id)).all()]


# --- 1) Recht "darf Rechnungen erstellen" ------------------------------------------------

def test_mitarbeiter_darf_rechnung_erst_mit_freigabe_vom_chef(client, session, werkstatt):
    kva = angenommener_kva(client, session)
    stammdaten_eintragen(session, kva)
    tom = als_mitarbeiter(session, werkstatt)

    seite = tom.get(f"/meister/kva/{kva.id}").text
    assert "Die Rechnung erstellt bei euch der Chef" in seite
    assert "Rechnung erstellen</button>" not in seite
    assert tom.post(f"/meister/kva/{kva.id}/rechnung",
                    data={"leistungsdatum": "2026-12-16"}).status_code == 403

    # Tom darf das Recht nicht selbst einschalten
    tom_id = session.exec(select(Nutzer).where(Nutzer.email == "tom@test.de")).one().id
    assert tom.post(f"/meister/team/{tom_id}/rechte", data={"darf_rechnungen": "true"}).status_code == 403

    # Der Chef schaltet es in den Einstellungen ein
    assert "Team und Rechte" in client.get("/meister/einstellungen").text
    client.post(f"/meister/team/{tom_id}/rechte", data={"darf_rechnungen": "true"})
    assert "Rechnung erstellen</button>" in tom.get(f"/meister/kva/{kva.id}").text
    tom.post(f"/meister/kva/{kva.id}/rechnung", data={"leistungsdatum": "2026-12-16"})
    assert session.exec(select(Rechnung)).one().rechnungsnummer == "RE-00001"

    # ... und wieder aus
    client.post(f"/meister/team/{tom_id}/rechte", data={})
    session.expire_all()
    assert session.get(Nutzer, tom_id).darf_rechnungen is False


# --- 2) Kennzeichen + Land --------------------------------------------------------------

def test_kennzeichen_wird_einheitlich():
    assert kennzeichen_schoen("ver-vq12", "D") == "VER-VQ 12"
    assert kennzeichen_schoen("VER - VQ 12", "D") == "VER-VQ 12"
    assert kennzeichen_schoen("  ol   x 1e ", "D") == "OL X 1E"
    assert kennzeichen_schoen("ver vq 12", "D") == "VER VQ 12"   # Leerzeichen bleiben, nur einheitlich
    assert kennzeichen_schoen("w-12345a", "A") == "W-12345A"     # Ausland: nur Grossbuchstaben


def test_neuer_auftrag_mit_land_und_land_auf_dem_pdf(client, session, werkstatt):
    client.post("/meister/auftraege/neu", data={
        "kennzeichen": "gn-ab12", "land": "NL", "marke": "Opel", "modell": "Astra",
        "kunde_name": "Jan", "befund": "Licht"})
    fahrzeug = session.exec(select(Fahrzeug)).one()
    assert (fahrzeug.kennzeichen, fahrzeug.land) == ("GN-AB12", "NL")
    seite = client.get("/meister/auftraege/neu").text
    assert 'placeholder="z. B. VER-VQ 12"' in seite and '<select name="land"' in seite

    auftrag = session.exec(select(Auftrag)).one()
    session.add(Preisposition(werkstatt_id=werkstatt.id, bezeichnung="Lampe", preis_cent=500))
    session.commit()
    preis = session.exec(select(Preisposition)).one()
    ki({"teile": [{"preisposition_id": preis.id, "menge": 1}], "arbeit": []})
    kva = client.post(f"/auftraege/{auftrag.id}/kva", json={}).json()
    assert "GN-AB12 \\(NL\\)" in pdf_text(client.get(f"/meister/kva/{kva['id']}.pdf").content)


def test_unbekanntes_land_wird_d(client, session, werkstatt):
    client.post("/meister/auftraege/neu", data={
        "kennzeichen": "ol-x 1", "land": "XYZ", "kunde_name": "Erika", "befund": "Bremse"})
    assert session.exec(select(Fahrzeug)).one().land == "D"


# --- 3) Aus Preisliste waehlen / Preise neu zuordnen -------------------------------------

def test_preisliste_suche(client, session):
    entwurf(client, session)
    treffer = client.get("/preisliste/suche", params={"q": "brems"}).json()["treffer"]
    assert [t["bezeichnung"] for t in treffer] == ["Bremsbeläge vorne"]
    assert len(client.get("/preisliste/suche").json()["treffer"]) == 2  # leer = alle


def test_preis_fehlt_zeile_aus_preisliste_waehlen(client, session, werkstatt):
    kva, _ = entwurf(client, session, {"teile": [], "arbeit": [],
                                       "fehlt": [{"bezeichnung": "Rücklicht", "menge": 2}]})
    zeile = kva["positionen"][0]
    assert zeile["preis_fehlt"]
    assert "📋 Aus Preisliste" in client.get(f"/meister/kva/{kva['id']}").text

    oel = session.exec(select(Preisposition).where(Preisposition.bezeichnung == "Motoröl 5W-30")).one()
    neu = client.patch(f"/kva/{kva['id']}/positionen/{zeile['id']}",
                       json={"preisposition_id": oel.id}).json()
    p = neu["positionen"][0]
    assert (p["bezeichnung"], p["einzelpreis_cent"], p["menge"], p["preis_fehlt"]) == \
        ("Motoröl 5W-30", 1250, 2, False)

    # Neue Zeile direkt aus der Preisliste
    neu = client.post(f"/kva/{kva['id']}/positionen", json={"preisposition_id": oel.id}).json()
    assert neu["positionen"][-1]["einzelpreis_cent"] == 1250

    # Fremde oder unbekannte Preise gehen nicht
    assert client.post(f"/kva/{kva['id']}/positionen", json={"preisposition_id": 999}).status_code == 404


def test_preise_neu_zuordnen_nach_ergaenzter_preisliste(client, session, werkstatt):
    kva, _ = entwurf(client, session, {"teile": [], "arbeit": [], "fehlt": [
        {"bezeichnung": "Rücklicht rechts"}, {"bezeichnung": "Scheibenwischer"}]})
    # Nichts in der Preisliste -> nichts zugeordnet
    antwort = client.post(f"/kva/{kva['id']}/preise-zuordnen").json()
    assert (antwort["zugeordnet"], antwort["noch_offen"]) == (0, 2)

    # Chef traegt das Ruecklicht nach (etwas anders geschrieben)
    session.add(Preisposition(werkstatt_id=werkstatt.id, bezeichnung="Rücklicht-Rechts",
                              preis_cent=4280))
    session.commit()
    antwort = client.post(f"/kva/{kva['id']}/preise-zuordnen", params={"stand": antwort["stand"]}).json()
    assert (antwort["zugeordnet"], antwort["noch_offen"]) == (1, 1)
    zeilen = {p["bezeichnung"]: p for p in antwort["positionen"]}
    assert zeilen["Rücklicht-Rechts"]["einzelpreis_cent"] == 4280
    assert not zeilen["Rücklicht-Rechts"]["preis_fehlt"]
    assert zeilen["Scheibenwischer"]["preis_fehlt"]


def test_zuordnen_ueber_artikelnummer(client, session, werkstatt):
    kva, _ = entwurf(client, session, {"teile": [], "arbeit": [], "fehlt": [{"bezeichnung": "Leuchte"}]})
    zeile = kva["positionen"][0]
    client.patch(f"/kva/{kva['id']}/positionen/{zeile['id']}", json={"artikelnummer": "312 994-15"})
    session.add(Preisposition(werkstatt_id=werkstatt.id, bezeichnung="Rückleuchte VOLVO",
                              preis_cent=42824, artikelnummer="31299415"))
    session.commit()
    antwort = client.post(f"/kva/{kva['id']}/preise-zuordnen").json()
    assert antwort["zugeordnet"] == 1
    assert antwort["positionen"][0]["einzelpreis_cent"] == 42824


# --- 5) + 6) Neue Zeilen leer, Zahlenfelder mit grauem 0,00 ------------------------------

def test_neue_zeile_ist_leer_und_ohne_bezeichnung_nicht_sendbar(client, session):
    kva, _ = entwurf(client, session)
    neu = client.post(f"/kva/{kva['id']}/positionen", json={"art": "teil"}).json()
    assert neu["positionen"][-1]["bezeichnung"] == ""
    seite = client.get(f"/meister/kva/{kva['id']}").text
    assert 'value="" placeholder="0,00"' in seite                 # Preis leer, grau 0,00
    assert 'placeholder="z. B. Bremsscheibe vorne"' in seite
    antwort = client.post(f"/meister/kva/{kva['id']}/senden", json={"weg": "link"})
    assert antwort.status_code == 409
    assert "Bezeichnung" in antwort.json()["detail"]
    js = client.get("/static/kva.js").text
    assert "feld.select()" in js and "steht kein Preis (0,00 €)" in js


# --- 7) Senden mit Auswahl ----------------------------------------------------------------

def test_senden_per_whatsapp_merkt_weg_und_zeit(client, session):
    kva, _ = entwurf(client, session)
    seite = client.get(f"/meister/kva/{kva['id']}").text
    assert 'id="senden-dialog"' in seite and "An Kunden senden …" in seite
    # Noch nichts gewaehlt -> noch Entwurf
    assert session.get(Kostenvoranschlag, kva["id"]).status == KVAStatus.ENTWURF

    antwort = client.post(f"/meister/kva/{kva['id']}/senden",
                          json={"weg": "whatsapp", "stand": kva["stand"]}).json()
    assert antwort["whatsapp"].startswith("https://wa.me/")
    assert "/k/" in antwort["link"] and antwort["ziel"].endswith("meldung=gesendet_whatsapp")
    gespeichert = session.get(Kostenvoranschlag, kva["id"])
    session.refresh(gespeichert)
    assert gespeichert.status == KVAStatus.FREIGEGEBEN
    assert gespeichert.gesendet_weg == "whatsapp" and gespeichert.gesendet_am is not None
    assert protokoll(session, kva["id"]) == ["An Kunden gesendet: WhatsApp"]

    seite = client.get(f"/meister/kva/{kva['id']}").text
    assert "An den Kunden gesendet per WhatsApp" in seite
    assert "noch nicht geöffnet" in seite
    assert "per WhatsApp" in client.get(f"/meister/auftraege/{gespeichert.auftrag_id}").text

    # Nochmal per QR-Code (Kunde kommt vorbei): erlaubt, solange er nicht geantwortet hat
    client.post(f"/meister/kva/{kva['id']}/senden", json={"weg": "qr"})
    assert "<details class=\"qr-kasten\" open>" in client.get(
        f"/meister/kva/{kva['id']}?meldung=gesendet_qr").text


def test_senden_mit_altem_stand_geht_nicht(client, session):
    kva, belaege = entwurf(client, session)
    client.patch(f"/kva/{kva['id']}/positionen/{kva['positionen'][0]['id']}", json={"menge": 2})
    antwort = client.post(f"/meister/kva/{kva['id']}/senden", json={"weg": "link", "stand": kva["stand"]})
    assert antwort.status_code == 409
    assert session.get(Kostenvoranschlag, kva["id"]).status == KVAStatus.ENTWURF


def test_senden_per_email(client, session, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setattr(email_versand.smtplib, "SMTP", FakeSMTP)
    FakeSMTP.gesendet = []
    kva, _ = entwurf(client, session)
    antwort = client.post(f"/meister/kva/{kva['id']}/senden", json={"weg": "email", "an": "erika@example.com"})
    assert antwort.status_code == 200
    assert FakeSMTP.gesendet[0]["To"] == "erika@example.com"
    assert session.exec(select(Kunde)).one().email == "erika@example.com"
    assert protokoll(session, kva["id"]) == ["An Kunden gesendet: E-Mail"]


def test_email_klappt_nicht_dann_bleibt_entwurf(client, session, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")

    class KaputtSMTP(FakeSMTP):
        def send_message(self, nachricht):
            raise OSError("Server weg")
    monkeypatch.setattr(email_versand.smtplib, "SMTP", KaputtSMTP)
    kva, _ = entwurf(client, session)
    antwort = client.post(f"/meister/kva/{kva['id']}/senden", json={"weg": "email", "an": "e@example.com"})
    assert antwort.status_code == 409 and "nicht verschickt" in antwort.json()["detail"]
    session.expire_all()
    gespeichert = session.get(Kostenvoranschlag, kva["id"])
    assert gespeichert.status == KVAStatus.ENTWURF and gespeichert.kunden_token is None


def test_email_ohne_smtp_wird_abgelehnt(client, session):
    kva, _ = entwurf(client, session)
    assert client.post(f"/meister/kva/{kva['id']}/senden",
                       json={"weg": "email", "an": "e@example.com"}).status_code == 409
    assert client.post(f"/meister/kva/{kva['id']}/senden", json={"weg": "fax"}).status_code == 400


def test_kollege_sieht_wie_gesendet_wurde(client, session, werkstatt):
    kva, _ = entwurf(client, session)
    tom = als_mitarbeiter(session, werkstatt)
    vorher = tom.get(f"/meister/auftraege/{session.get(Kostenvoranschlag, kva['id']).auftrag_id}/zustand").json()
    client.post(f"/meister/kva/{kva['id']}/senden", json={"weg": "link"})
    auftrag_id = session.get(Kostenvoranschlag, kva["id"]).auftrag_id
    nachher = tom.get(f"/meister/auftraege/{auftrag_id}/zustand").json()
    assert vorher != nachher   # Toms Seite laedt sich neu
    assert "per Link kopiert" in tom.get(f"/meister/kva/{kva['id']}").text


# --- 8) Freigabe-Nachweis ----------------------------------------------------------------

HANDY = {"user-agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
                       "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"}


def test_freigabe_nachweis_im_verlauf(client, anonym, session, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setattr(email_versand.smtplib, "SMTP", FakeSMTP)
    FakeSMTP.gesendet = []
    kva, _ = entwurf(client, session)
    client.post(f"/meister/kva/{kva['id']}/senden", json={"weg": "email", "an": "erika@example.com"})
    token = session.get(Kostenvoranschlag, kva["id"]).kunden_token

    # Meister schaut sich "So sieht es der Kunde" an -> zaehlt NICHT als geoeffnet
    client.get(f"/k/{token}")
    assert session.get(Kostenvoranschlag, kva["id"]).kunde_geoeffnet_am is None

    # Kunde (ohne Login, mit Handy) oeffnet und gibt frei
    client.cookies.clear()
    anonym.get(f"/k/{token}", headers=HANDY)
    anonym.get(f"/k/{token}", headers=HANDY)   # zweites Mal: kein neuer Eintrag
    seite = anonym.post(f"/k/{token}/annehmen", headers=HANDY).text
    assert "Kopie für Ihre Unterlagen speichern" in seite
    assert "Kopie haben wir Ihnen auch per E-Mail geschickt" in seite

    assert protokoll(session, kva["id"]) == [
        "An Kunden gesendet: E-Mail", "Vom Kunden zum ersten Mal geöffnet",
        "Vom Kunden freigegeben (über den Link)", "Kopie als PDF per E-Mail an den Kunden"]
    eintrag = session.exec(select(KVAProtokoll).where(KVAProtokoll.was.startswith("Vom Kunden frei"))).one()
    assert "iPhone, Safari" in eintrag.details and "Version 1" in eintrag.details
    assert "65,45 €" in eintrag.details

    # Kopie an den Kunden: mit PDF im Anhang, und auf dem PDF steht die Freigabe
    kopie = FakeSMTP.gesendet[-1]
    assert kopie["To"] == "erika@example.com"
    anhang = next(kopie.iter_attachments())
    assert anhang.get_filename().endswith(".pdf")
    assert "Freigegeben:" in pdf_text(anhang.get_content())
    assert "online \\374ber den Kundenlink" in pdf_text(anhang.get_content())

    # PDF zum Speichern fuer den Kunden
    pdf = anonym.get(f"/k/{token}/kostenvoranschlag.pdf?herunterladen=1")
    assert pdf.headers["content-disposition"].startswith("attachment")


def test_verlauf_auf_der_kva_seite_und_telefonisch(client, session):
    kva, _ = entwurf(client, session)
    client.post(f"/meister/kva/{kva['id']}/senden", json={"weg": "qr"})
    client.post(f"/meister/kva/{kva['id']}/telefonisch", data={"entscheidung": "angenommen"})
    seite = client.get(f"/meister/kva/{kva['id']}").text
    assert "Verlauf / Freigabe-Nachweis (2)" in seite
    assert "Kunde hat am Telefon freigegeben (eingetragen)" in seite
    assert "An Kunden gesendet: QR-Code (Kunde vor Ort)" in seite


def test_altes_freigeben_formular_geht_weiter(client, session):
    """Ohne JavaScript: Formular ohne Auswahl sendet trotzdem (Weg "Link")."""
    kva, _ = entwurf(client, session)
    client.post(f"/meister/kva/{kva['id']}/freigeben", data={"stand": kva["stand"]})
    gespeichert = session.get(Kostenvoranschlag, kva["id"])
    session.refresh(gespeichert)
    assert gespeichert.status == KVAStatus.FREIGEGEBEN and gespeichert.gesendet_weg == "link"


def test_leere_bezeichnung_altes_formular(client, session):
    kva, _ = entwurf(client, session)
    zeile = kva["positionen"][0]
    client.patch(f"/kva/{kva['id']}/positionen/{zeile['id']}", json={"bezeichnung": "  "})
    antwort = client.post(f"/meister/kva/{kva['id']}/freigeben", follow_redirects=False)
    assert "Bezeichnung" in antwort.headers["location"] or "Bezeichnung" in client.get(
        antwort.headers["location"]).text
    assert session.get(KVAPosition, zeile["id"]) is not None
