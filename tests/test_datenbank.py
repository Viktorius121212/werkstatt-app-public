"""Tests: Datenbank wird beim Start automatisch auf den neuesten Stand gebracht (Alembic)."""

import sqlite3

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect
from sqlmodel import SQLModel, create_engine

from app import modelle  # noqa: F401
from app.datenbank import DatenbankPasstNicht, datenbank_vorbereiten, fehlende_spalten


def datei_engine(tmp_path):
    return create_engine(f"sqlite:///{tmp_path / 'test.db'}")


def test_neue_datenbank_bekommt_alle_tabellen(tmp_path):
    engine = datei_engine(tmp_path)
    datenbank_vorbereiten(engine)
    with engine.connect() as v:
        assert fehlende_spalten(v) == []
        assert "alembic_version" in inspect(v).get_table_names()


def test_migrationen_passen_genau_zu_modelle_py(tmp_path):
    """Wer modelle.py aendert, muss auch einen Bauschritt anlegen:
    alembic revision --autogenerate -m "..."   Sonst schlaegt dieser Test fehl."""
    engine = datei_engine(tmp_path)
    datenbank_vorbereiten(engine)
    with engine.connect() as v:
        unterschiede = compare_metadata(MigrationContext.configure(v), SQLModel.metadata)
    assert unterschiede == []


def test_zweiter_start_aendert_nichts(tmp_path):
    engine = datei_engine(tmp_path)
    datenbank_vorbereiten(engine)
    datenbank_vorbereiten(engine)   # darf nicht meckern


def test_alte_passende_datenbank_wird_uebernommen(tmp_path):
    """Datenbank von vor Alembic, aber mit allen Spalten: wird einfach markiert."""
    engine = datei_engine(tmp_path)
    SQLModel.metadata.create_all(engine)
    datenbank_vorbereiten(engine)
    with engine.connect() as v:
        assert "alembic_version" in inspect(v).get_table_names()


def test_alte_unpassende_datenbank_gibt_klare_meldung(tmp_path):
    engine = datei_engine(tmp_path)
    SQLModel.metadata.create_all(engine)
    roh = sqlite3.connect(tmp_path / "test.db")
    roh.execute("ALTER TABLE kostenvoranschlag DROP COLUMN stand")
    roh.commit()
    roh.close()
    with pytest.raises(DatenbankPasstNicht, match="kostenvoranschlag.stand"):
        datenbank_vorbereiten(engine)
