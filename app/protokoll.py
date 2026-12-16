"""
Freigabe-Nachweis: Was ist mit einem KVA passiert, wann, auf welchem Weg?

Bild dazu: das Fahrtenbuch des Kostenvoranschlags. Steht spaeter jemand in der
Werkstatt und sagt "Das habe ich nie freigegeben", kann man nachsehen:
gesendet per WhatsApp am ..., vom Kunden geoeffnet am ..., freigegeben am ...
mit welchem Geraet. Es wird nur hineingeschrieben, nie geaendert.
"""

from typing import Optional

from sqlmodel import Session, select

from app.modelle import Kostenvoranschlag, KVAProtokoll

WEGE = {"whatsapp": "WhatsApp", "email": "E-Mail", "qr": "QR-Code (Kunde vor Ort)", "link": "Link kopiert"}


def eintragen(session: Session, kva: Kostenvoranschlag, was: str, wer: Optional[str] = None,
              details: Optional[str] = None) -> None:
    """Eine Zeile ins Protokoll. Speichert erst mit dem naechsten commit des Aufrufers."""
    session.add(KVAProtokoll(kva_id=kva.id, was=was[:300], wer=(wer or None),
                             details=(details or "")[:1000] or None))


def geraet(request) -> str:
    """Kurze Beschreibung des Geraets aus dem Browser (z. B. 'iPhone, Safari')."""
    text = (request.headers.get("user-agent") or "")
    teile = []
    for wort, name in [("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
                       ("Windows", "Windows"), ("Macintosh", "Mac"), ("Linux", "Linux")]:
        if wort in text:
            teile.append(name)
            break
    for wort, name in [("Edg/", "Edge"), ("SamsungBrowser", "Samsung Internet"), ("Firefox", "Firefox"),
                       ("CriOS", "Chrome"), ("Chrome", "Chrome"), ("Safari", "Safari")]:
        if wort in text:
            teile.append(name)
            break
    kurz = ", ".join(teile) or "unbekanntes Gerät"
    return f"{kurz} ({text[:200]})" if text else kurz


def verlauf(session: Session, kva_id: int) -> list[KVAProtokoll]:
    return session.exec(select(KVAProtokoll).where(KVAProtokoll.kva_id == kva_id)
                        .order_by(KVAProtokoll.zeit, KVAProtokoll.id)).all()
