"""Tests fuer Baustein 4: Kundenlink, Freigeben/Ablehnen, WhatsApp, E-Mail."""

from app import email_versand
from app.ki import hole_ki
from app.kundenlink import telefon_fuer_whatsapp, whatsapp_link
from app.main import app
from app.modelle import Auftrag, Auftragsstatus, Kostenvoranschlag
from tests.test_kva import fake_ki_mit_vorschlag, lege_auftrag_an


def freigegebener_kva(client, session):
    """Auftrag anlegen, KVA erstellen, vom Meister freigeben. Gibt den KVA zurueck."""
    auftrag, belaege = lege_auftrag_an(session)
    app.dependency_overrides[hole_ki] = lambda: fake_ki_mit_vorschlag({
        "teile": [{"preisposition_id": belaege.id, "menge": 1}], "arbeit": []})
    kva_id = client.post(f"/auftraege/{auftrag.id}/kva", json={}).json()["id"]
    client.post(f"/kva/{kva_id}/freigeben")
    kva = session.get(Kostenvoranschlag, kva_id)
    session.refresh(kva)
    return kva


def test_token_erst_nach_freigabe(client, session):
    auftrag, belaege = lege_auftrag_an(session)
    app.dependency_overrides[hole_ki] = lambda: fake_ki_mit_vorschlag({
        "teile": [{"preisposition_id": belaege.id, "menge": 1}], "arbeit": []})
    kva = client.post(f"/auftraege/{auftrag.id}/kva", json={}).json()
    assert kva["kunden_token"] is None
    kva = client.post(f"/kva/{kva['id']}/freigeben").json()
    assert len(kva["kunden_token"]) >= 30   # lang und zufaellig


def test_kunde_sieht_kva_ohne_login(client, session):
    kva = freigegebener_kva(client, session)
    antwort = client.get(f"/k/{kva.kunden_token}")
    assert antwort.status_code == 200
    assert "Testwerkstatt" in antwort.text
    assert "Bremsbeläge vorne" in antwort.text
    assert "65,45 €" in antwort.text   # brutto
    assert "Freigeben" in antwort.text


def test_falscher_token_gibt_404(client, session):
    freigegebener_kva(client, session)
    assert client.get("/k/geraten123").status_code == 404


def test_kunde_gibt_frei(client, session):
    kva = freigegebener_kva(client, session)
    antwort = client.post(f"/k/{kva.kunden_token}/annehmen")
    assert antwort.status_code == 200
    assert "Freigegeben am" in antwort.text

    session.refresh(kva)
    assert kva.kunde_entscheidung.value == "angenommen"
    assert kva.kunde_entschieden_am is not None
    assert session.get(Auftrag, kva.auftrag_id).status == Auftragsstatus.FREIGEGEBEN

    # Zweimal entscheiden geht nicht
    assert client.post(f"/k/{kva.kunden_token}/ablehnen").status_code == 409


def test_kunde_lehnt_ab_mit_nachricht(client, session):
    kva = freigegebener_kva(client, session)
    client.post(f"/k/{kva.kunden_token}/ablehnen", data={"nachricht": "Zu teuer"})
    session.refresh(kva)
    assert kva.kunde_entscheidung.value == "abgelehnt"
    assert kva.kunde_nachricht == "Zu teuer"

    # Der Meister sieht das auf seiner KVA-Seite
    seite = client.get(f"/meister/kva/{kva.id}").text
    assert "hat abgelehnt" in seite
    assert "Zu teuer" in seite


def test_meister_traegt_telefonische_zusage_ein(client, session):
    kva = freigegebener_kva(client, session)
    client.post(f"/meister/kva/{kva.id}/telefonisch", data={"entscheidung": "angenommen"})
    session.refresh(kva)
    assert kva.kunde_entscheidung.value == "angenommen"
    assert kva.telefonisch is True


def test_meister_seite_zeigt_link_und_whatsapp(client, session):
    kva = freigegebener_kva(client, session)
    seite = client.get(f"/meister/kva/{kva.id}").text
    assert f"/k/{kva.kunden_token}" in seite
    assert "https://wa.me/" in seite
    assert "Link kopieren" in seite
    assert "E-Mail-Versand ist noch nicht eingerichtet" in seite  # kein SMTP im Test


def test_telefon_fuer_whatsapp():
    assert telefon_fuer_whatsapp("0171 / 123 45 67") == "491711234567"
    assert telefon_fuer_whatsapp("+49 171 1234567") == "491711234567"
    assert telefon_fuer_whatsapp("0049 171 1234567") == "491711234567"
    assert telefon_fuer_whatsapp(None) == ""
    assert whatsapp_link("0171 1", "Hallo Welt") == "https://wa.me/491711?text=Hallo%20Welt"


class FakeSMTP:
    """Tut so, als waere es ein Mailserver. Merkt sich die verschickten Mails."""
    gesendet = []

    def __init__(self, host, port, timeout=None):
        self.host = host

    def starttls(self):
        pass

    def login(self, benutzer, passwort):
        pass

    def send_message(self, nachricht):
        FakeSMTP.gesendet.append(nachricht)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


def test_email_mit_werkstattname_und_reply_to(client, session, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_ABSENDER", "kva@zorion.tech")
    monkeypatch.setattr(email_versand.smtplib, "SMTP", FakeSMTP)
    FakeSMTP.gesendet = []

    kva = freigegebener_kva(client, session)
    seite = client.get(f"/meister/kva/{kva.id}").text
    assert "Per E-Mail schicken" in seite

    antwort = client.post(f"/meister/kva/{kva.id}/email", data={"an": "kunde@example.com"})
    assert "E-Mail an den Kunden wurde verschickt" in antwort.text

    mail = FakeSMTP.gesendet[0]
    assert mail["To"] == "kunde@example.com"
    assert mail["From"] == "Testwerkstatt <kva@zorion.tech>"
    assert mail["Reply-To"] == "t@example.com"
    assert f"/k/{kva.kunden_token}" in mail.get_content()


# --- Link kommt beim Kunden kaputt an (z. B. WhatsApp schneidet das Ende ab) -------------------

def test_token_nur_buchstaben_und_ziffern():
    from app.kundenlink import token_erzeugen
    for _ in range(200):
        token = token_erzeugen()
        assert len(token) == 32 and token.isalnum()


def test_abgeschnittener_link_findet_den_kva_trotzdem(client, session, anonym):
    kva = freigegebener_kva(client, session)
    kva.kunden_token = "abcDEF1234567890abcDEF1234567890_"  # alter Link mit "_" am Ende
    session.add(kva)
    session.commit()
    seite = anonym.get("/k/abcDEF1234567890abcDEF1234567890")  # Messenger hat "_" weggelassen
    assert seite.status_code == 200 and "Kostenvoranschlag" in seite.text
    assert anonym.get("/k/abcDEF12").status_code == 404  # zu kurz: wird nicht geraten


def test_nicht_gefundener_link_steht_im_fehlerprotokoll(client, session, anonym):
    from sqlmodel import select
    from app.modelle import Fehlerbericht
    seite = anonym.get("/k/gibtesnicht")
    assert seite.status_code == 404 and "gibt es nicht" in seite.text
    eintrag = session.exec(select(Fehlerbericht)).one()
    assert eintrag.ort == "Kundenlink geöffnet" and "11 Zeichen lang" in eintrag.meldung


def test_leerzeichen_im_link_wird_ignoriert(client, session, anonym):
    """Viktors Fall: "/k/ R3KIC..." - beim Weiterleiten rutscht ein Leerzeichen in den Link."""
    kva = freigegebener_kva(client, session)
    seite = anonym.get(f"/k/%20{kva.kunden_token}")
    assert seite.status_code == 200 and "Kostenvoranschlag" in seite.text
    assert f'action="/k/{kva.kunden_token}/annehmen"' in seite.text  # Knoepfe mit sauberem Link
    antwort = anonym.post(f"/k/%20{kva.kunden_token}/annehmen", follow_redirects=False)
    assert antwort.headers["location"] == f"/k/{kva.kunden_token}"


def test_basis_url_mit_leerzeichen(monkeypatch):
    from app.kundenlink import kundenlink
    monkeypatch.setenv("BASIS_URL", ' "http://192.168.178.61:8000/" ')
    assert kundenlink(None, "abc") == "http://192.168.178.61:8000/k/abc"


def test_qr_code_auf_der_kva_seite(client, session):
    kva = freigegebener_kva(client, session)
    seite = client.get(f"/meister/kva/{kva.id}").text
    assert "QR-Code zum Abscannen" in seite and "<svg" in seite
