"""
Alembic-Einstellungen: Wie kommt Alembic an die Datenbank und an unsere Tabellen?

Alembic ist der "Umbau-Trupp" fuer die Datenbank. Jede Datei in versions/ ist ein
Bauschritt (z. B. "Spalte zustaendig_id dazu"). Beim Start der App fuehrt
app/datenbank.py automatisch alle noch fehlenden Schritte aus. Die Daten bleiben erhalten.
"""

from enum import Enum

import sqlalchemy as sa
from alembic import context
from alembic.operations import ops
from sqlmodel import SQLModel

from app import modelle  # noqa: F401  (damit alle Tabellen bekannt sind)
from app.datenbank import engine

ziel = SQLModel.metadata


def standardwert_als_text(wert) -> str:
    """Python-Standardwert -> Text fuer die Datenbank ("DEFAULT ...")."""
    if isinstance(wert, bool):
        return "1" if wert else "0"
    if isinstance(wert, Enum):
        return wert.name  # SQLAlchemy speichert bei Enums den Namen
    return str(wert)


def standardwerte_ergaenzen(context, revision, directives) -> None:
    """Hilfe beim Erzeugen neuer Bauschritte (alembic revision --autogenerate).

    Problem: Kommt eine neue Pflicht-Spalte (z. B. "stand: int = 0") zu einer Tabelle,
    in der schon Zeilen stehen, weiss die Datenbank nicht, was sie bei den alten
    Zeilen eintragen soll -> Fehler. Wir tragen deshalb den Standardwert aus
    modelle.py automatisch als DEFAULT ein.
    """
    for skript in directives:
        for gruppe in skript.upgrade_ops.ops:
            schritte = gruppe.ops if isinstance(gruppe, ops.ModifyTableOps) else [gruppe]
            for schritt in schritte:
                if not isinstance(schritt, ops.AddColumnOp):
                    continue
                spalte = schritt.column
                if spalte.nullable or spalte.server_default is not None:
                    continue
                vorlage = ziel.tables[schritt.table_name].c[spalte.name].default
                if vorlage is not None and vorlage.is_scalar:
                    spalte.server_default = sa.DefaultClause(standardwert_als_text(vorlage.arg))


def mit_verbindung(verbindung) -> None:
    context.configure(
        connection=verbindung,
        target_metadata=ziel,
        # SQLite kann Spalten nur umstaendlich aendern: "batch" baut die Tabelle dann neu
        render_as_batch=verbindung.dialect.name == "sqlite",
        process_revision_directives=standardwerte_ergaenzen,
    )
    with context.begin_transaction():
        context.run_migrations()


# Die App gibt ihre Verbindung mit (app/datenbank.py). Ruft man "alembic" im Terminal auf,
# nehmen wir die normale Datenbank aus DATENBANK_URL.
verbindung = context.config.attributes.get("verbindung")
if verbindung is not None:
    mit_verbindung(verbindung)
else:
    with engine.connect() as neue_verbindung:
        mit_verbindung(neue_verbindung)
        neue_verbindung.commit()
