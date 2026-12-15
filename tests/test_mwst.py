"""Tests fuer die Mehrwertsteuer-Berechnung (app/kva.py)."""

from app.kva import mwst_berechnen



def test_mwst_19_prozent():
    assert mwst_berechnen(10000, 19) == 1900   # 100,00 EUR -> 19,00 EUR
    assert mwst_berechnen(5500, 19) == 1045    # 55,00 EUR -> 10,45 EUR
    assert mwst_berechnen(20500, 19) == 3895   # 205,00 EUR -> 38,95 EUR
    assert mwst_berechnen(0, 19) == 0
