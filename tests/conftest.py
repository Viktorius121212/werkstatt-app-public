"""
Gemeinsame Vorbereitung fuer alle Tests.

Jeder Test bekommt eine frische, leere Datenbank im Arbeitsspeicher.
So stoeren sich Tests nicht gegenseitig und die echte werkstatt.db bleibt unberuehrt.
"""

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from app import modelle  # noqa: F401  (damit alle Tabellen bekannt sind)
from app.datenbank import hole_session
from app.main import app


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
def client(session):
    # Die App soll im Test unsere Test-Datenbank benutzen, nicht die echte.
    app.dependency_overrides[hole_session] = lambda: session
    yield TestClient(app)
    app.dependency_overrides.clear()
