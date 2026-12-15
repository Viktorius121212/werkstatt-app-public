"""
UEBUNG: Mehrwertsteuer berechnen.

Aufgabe: Schreib die Funktion mwst_berechnen() in app/kva.py fertig.
Dann die Zeile "@pytest.mark.skip(...)" unten loeschen und "pytest" starten.

Tipps (keine Loesung):
1. Prozent heisst "von hundert": 19 % von etwas = etwas * 19 / 100.
2. Das Ergebnis muss ein int sein (ganze Cent). Schau dir round() an.
3. Probier im Kopf: 10000 Cent netto, 19 % -> wie viel Cent MwSt.?
4. Knifflig: 1 Cent netto -> 0,19 Cent MwSt. Was soll da rauskommen?

assert heisst: "Ich behaupte, das stimmt." Stimmt es nicht, schlaegt der Test fehl.
"""

import pytest

from app.kva import mwst_berechnen


@pytest.mark.skip(reason="Uebung fuer Viktor - zum Starten diese Zeile loeschen")
def test_mwst_19_prozent():
    assert mwst_berechnen(10000, 19) == 1900   # 100,00 EUR -> 19,00 EUR
    assert mwst_berechnen(5500, 19) == 1045    # 55,00 EUR -> 10,45 EUR
    assert mwst_berechnen(20500, 19) == 3895   # 205,00 EUR -> 38,95 EUR
    assert mwst_berechnen(0, 19) == 0
