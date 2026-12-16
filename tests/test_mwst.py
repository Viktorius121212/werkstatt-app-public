"""Tests fuer die Mehrwertsteuer-Berechnung (app/kva.py)."""

from app.kva import mwst_berechnen



def test_mwst_19_prozent():
    assert mwst_berechnen(10000, 19) == 1900   # 100,00 EUR -> 19,00 EUR
    assert mwst_berechnen(5500, 19) == 1045    # 55,00 EUR -> 10,45 EUR
    assert mwst_berechnen(20500, 19) == 3895   # 205,00 EUR -> 38,95 EUR
    assert mwst_berechnen(0, 19) == 0


def test_mwst_kaufmaennisch_gerundet():
    # 83,50 EUR x 19 % = 15,865 EUR -> kaufmaennisch 15,87 EUR (nicht 15,86)
    assert mwst_berechnen(8350, 19) == 1587
    assert mwst_berechnen(8250, 19) == 1568    # 15,675 -> 15,68
    assert mwst_berechnen(1050, 7) == 74       # 0,735 -> 0,74


def test_zeilensumme_kaufmaennisch_gerundet():
    from app.kva import zeilensumme_cent
    from app.modelle import KVAPosition
    # 2,5 x 0,05 EUR = 12,5 Cent -> 13 Cent
    assert zeilensumme_cent(KVAPosition(kva_id=1, werkstatt_id=1, bezeichnung="x",
                                        menge=2.5, einzelpreis_cent=5)) == 13
    # 1,1 x 15,82 EUR = 17,402 -> 17,40 EUR
    assert zeilensumme_cent(KVAPosition(kva_id=1, werkstatt_id=1, bezeichnung="x",
                                        menge=1.1, einzelpreis_cent=1582)) == 1740
