"""Tests fuer Baustein 3: die Meister-Oberflaeche (HTML-Seiten).

Hier pruefen wir nicht das Aussehen, sondern ob die richtigen Texte auf der
Seite stehen. antwort.text ist die komplette HTML-Seite als ein langer Text.
"""

import pytest

from app.ki import hole_ki
from app.main import app
from tests.test_kva import fake_ki_mit_vorschlag, lege_auftrag_an


def fake_ki_ohne_ki(befund, preisliste):
    """Tut so, als waere die KI nicht erreichbar gewesen (Stichwortsuche)."""
    return {"teile": [], "arbeit": [{"bezeichnung": "Arbeitszeit laut Befund", "stunden": 1}]}, "ohne_ki"


def test_auftragsliste_zeigt_kennzeichen(client, session):
    lege_auftrag_an(session)
    antwort = client.get("/meister")
    assert antwort.status_code == 200
    assert "OL-X 1" in antwort.text
    assert "Erika" in antwort.text


def test_auftrag_seite_zeigt_befund(client, session):
    auftrag, _ = lege_auftrag_an(session)
    antwort = client.get(f"/meister/auftraege/{auftrag.id}")
    assert antwort.status_code == 200
    assert "Bremsbelaege vorne verschlissen" in antwort.text
    assert "Kostenvoranschlag erstellen" in antwort.text


def test_unbekannter_auftrag_gibt_404(client):
    assert client.get("/meister/auftraege/999").status_code == 404


def test_kva_erstellen_ueber_formular(client, session):
    auftrag, belaege = lege_auftrag_an(session)
    app.dependency_overrides[hole_ki] = lambda: fake_ki_mit_vorschlag({
        "teile": [{"preisposition_id": belaege.id, "menge": 1}], "arbeit": []})

    # data=... schickt die Felder wie ein HTML-Formular
    antwort = client.post(f"/meister/auftraege/{auftrag.id}/kva",
                          data={"befund": "Belaege vorne runter"})
    # Der Test-Browser folgt der Weiterleitung automatisch zur KVA-Seite
    assert antwort.status_code == 200
    assert "/meister/kva/" in str(antwort.url)
    assert "Bremsbeläge vorne" in antwort.text
    assert "55,00 €" in antwort.text          # Einzelpreis
    assert "65,45 €" in antwort.text          # brutto: 55,00 + 19 % = 65,45
    assert "ohne KI-Unterstützung" not in antwort.text


def test_hinweis_wenn_ki_nicht_erreichbar(client, session):
    auftrag, _ = lege_auftrag_an(session)
    app.dependency_overrides[hole_ki] = lambda: fake_ki_ohne_ki
    antwort = client.post(f"/meister/auftraege/{auftrag.id}/kva",
                          data={"befund": "irgendwas klappert"})
    assert "ohne KI-Unterstützung" in antwort.text


def test_freigeben_sperrt_die_seite(client, session):
    auftrag, belaege = lege_auftrag_an(session)
    app.dependency_overrides[hole_ki] = lambda: fake_ki_mit_vorschlag({
        "teile": [{"preisposition_id": belaege.id, "menge": 1}], "arbeit": []})
    kva_seite = client.post(f"/meister/auftraege/{auftrag.id}/kva", data={"befund": "x"})
    kva_id = str(kva_seite.url).rstrip("/").split("/")[-1]

    antwort = client.post(f"/meister/kva/{kva_id}/freigeben")
    assert antwort.status_code == 200
    assert "An den Kunden gesendet" in antwort.text
    assert "disabled" in antwort.text           # Felder sind gesperrt
    assert "freigeben-formular" not in antwort.text  # kein Freigeben-Knopf mehr


def test_auftrag_seite_zeigt_kilometerstand(client, session):
    """Auf der Auftragsseite steht der Kilometerstand (z. B. "123456 km"),
    oder "unbekannt", wenn keiner eingetragen ist."""
    auftrag, _ = lege_auftrag_an(session)
    antwort = client.get(f"/meister/auftraege/{auftrag.id}")
    assert "unbekannt" in antwort.text

    # Jetzt einen Kilometerstand eintragen und nochmal schauen
    from app.modelle import Fahrzeug
    fahrzeug = session.get(Fahrzeug, auftrag.fahrzeug_id)
    fahrzeug.km_stand = 123456
    session.add(fahrzeug)
    session.commit()
    antwort = client.get(f"/meister/auftraege/{auftrag.id}")
    assert "123.456 km" in antwort.text
