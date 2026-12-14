"""Tests: Startet die App und antwortet sie?"""

from app.modelle import Werkstatt


def test_startseite(client):
    antwort = client.get("/")
    assert antwort.status_code == 200
    assert antwort.json() == {"nachricht": "Werkstatt-App laeuft"}


def test_werkstaetten_liste(client, session):
    session.add(Werkstatt(name="Testwerkstatt", email="test@example.com"))
    session.commit()

    antwort = client.get("/werkstaetten")
    assert antwort.status_code == 200
    assert antwort.json()[0]["name"] == "Testwerkstatt"
