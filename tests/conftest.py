"""
Gemeinsame Vorbereitung fuer alle Tests.

Jeder Test bekommt eine frische, leere Datenbank im Arbeitsspeicher.
So stoeren sich Tests nicht gegenseitig und die echte werkstatt.db bleibt unberuehrt.

Fixtures (pytest gibt sie jedem Test, der sie als Parameter nennt):
    session          Datenbank-Gespraech
    werkstatt        "Testwerkstatt" mit Nutzer meister@test.de / Passwort "geheim123" (Chef)
    client           Test-Browser, schon als meister@test.de angemeldet
    anonym           Test-Browser OHNE Anmeldung (wie ein Kunde)
"""

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from app import modelle  # noqa: F401  (damit alle Tabellen bekannt sind)
from app.datenbank import hole_session
from app.main import app
from app.modelle import Nutzer, Werkstatt
from app.sicherheit import passwort_hashen

TEST_EMAIL = "meister@test.de"
TEST_PASSWORT = "geheim123"


@pytest.fixture
def session():
    engine = create_engine(
        "sqlite://",  # leer = nur im Arbeitsspeicher
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


@pytest.fixture
def werkstatt(session):
    werkstatt = Werkstatt(name="Testwerkstatt", email="t@example.com", stundensatz_cent=10000)
    session.add(werkstatt)
    session.commit()
    session.add(Nutzer(werkstatt_id=werkstatt.id, email=TEST_EMAIL, rolle="chef",
                       passwort_hash=passwort_hashen(TEST_PASSWORT)))
    session.commit()
    session.refresh(werkstatt)
    return werkstatt


@pytest.fixture
def anonym(session):
    # Die App soll im Test unsere Test-Datenbank benutzen, nicht die echte.
    app.dependency_overrides[hole_session] = lambda: session
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def client(anonym, werkstatt):
    """Wie anonym, aber vorher ganz normal ueber das Login-Formular angemeldet."""
    antwort = anonym.post("/login", data={"email": TEST_EMAIL, "passwort": TEST_PASSWORT})
    assert antwort.status_code == 200, "Anmeldung im Test hat nicht geklappt"
    return anonym
