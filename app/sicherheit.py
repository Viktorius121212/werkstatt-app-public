"""
Passwoerter und Anmelde-Ausweise sicher behandeln (Baustein 6).

Bild dazu: Wir speichern nicht das Passwort, sondern nur einen "Fingerabdruck"
davon (Hash). Aus dem Fingerabdruck kann man das Passwort nicht zurueckrechnen.
Beim Anmelden machen wir vom eingegebenen Passwort wieder einen Fingerabdruck
und vergleichen die beiden.

Wir benutzen scrypt aus der Python-Standardbibliothek: absichtlich langsam,
damit Angreifer nicht Millionen Passwoerter pro Sekunde ausprobieren koennen.
Jedes Passwort bekommt ein eigenes "Salz" (Zufallswert), damit gleiche
Passwoerter verschiedene Fingerabdruecke haben.
"""

import hashlib
import hmac
import secrets

# scrypt-Einstellungen: N = Aufwand, r und p = Standardwerte
N, R, P = 2**14, 8, 1


def passwort_hashen(passwort: str) -> str:
    """'geheim' -> 'scrypt$16384$8$1$<salz>$<hash>'"""
    salz = secrets.token_bytes(16)
    wert = hashlib.scrypt(passwort.encode("utf-8"), salt=salz, n=N, r=R, p=P, dklen=32)
    return f"scrypt${N}${R}${P}${salz.hex()}${wert.hex()}"


def passwort_pruefen(passwort: str, gespeichert: str) -> bool:
    try:
        verfahren, n, r, p, salz_hex, wert_hex = gespeichert.split("$")
        if verfahren != "scrypt":
            return False
        wert = hashlib.scrypt(passwort.encode("utf-8"), salt=bytes.fromhex(salz_hex),
                              n=int(n), r=int(r), p=int(p), dklen=32)
    except (ValueError, TypeError):
        return False
    # compare_digest vergleicht in immer gleicher Zeit (verraet nichts ueber die Laenge)
    return hmac.compare_digest(wert.hex(), wert_hex)


def neues_token() -> str:
    """Zufaelliger Text fuer das Cookie."""
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    """Fingerabdruck des Cookie-Texts. Nur der landet in der Datenbank."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
