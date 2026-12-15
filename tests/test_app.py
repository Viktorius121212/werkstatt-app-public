"""Tests: Startet die App und antwortet sie?"""


def test_gesundheit(anonym):
    antwort = anonym.get("/gesundheit")
    assert antwort.status_code == 200
    assert antwort.json() == {"nachricht": "Werkstatt-App laeuft"}


def test_startseite_fuehrt_zum_login(anonym):
    antwort = anonym.get("/", follow_redirects=True)
    assert "/login" in str(antwort.url)
    assert "Anmelden" in antwort.text


def test_werkstaetten_liste_zeigt_nur_eigene(client, werkstatt):
    antwort = client.get("/werkstaetten")
    assert antwort.status_code == 200
    assert [w["name"] for w in antwort.json()] == ["Testwerkstatt"]
