"""
E-Mail-Versand (Baustein 4).

Bild dazu: Wir geben den Brief bei einer Poststelle ab (SMTP-Server, z. B. Brevo).
Auf dem Umschlag steht als Absender der NAME der Werkstatt, und "Antwort an"
ist die E-Mail-Adresse der Werkstatt. Antwortet der Kunde, landet das also
direkt bei der Werkstatt, nicht bei uns.

Einstellungen (Umgebungsvariablen). Fehlt SMTP_HOST, ist E-Mail aus und die
Oberflaeche zeigt nur den Link zum Kopieren / WhatsApp.
    SMTP_HOST       z. B. smtp-relay.brevo.com
    SMTP_PORT       Standard 587
    SMTP_BENUTZER   Login beim SMTP-Anbieter
    SMTP_PASSWORT   Passwort / SMTP-Schluessel
    SMTP_ABSENDER   Absender-Adresse, z. B. kva@zorion.tech (muss beim Anbieter freigeschaltet sein)
    SMTP_SSL        "1" = direkt verschluesselt (Port 465), sonst STARTTLS (Port 587)
"""

import os
import smtplib
from typing import Optional
from email.message import EmailMessage
from email.utils import formataddr


def email_aktiv() -> bool:
    return bool(os.getenv("SMTP_HOST"))


def email_senden(an: str, betreff: str, text: str, werkstatt_name: str,
                 werkstatt_email: str, anhaenge: Optional[list[tuple[str, bytes]]] = None) -> None:
    """Schickt eine einfache Text-E-Mail. Wirft einen Fehler, wenn es nicht klappt.

    anhaenge: PDF-Dateien als Liste von (Dateiname, Inhalt), z. B. die KVA-Kopie.
    """
    host = os.getenv("SMTP_HOST")
    if not host:
        raise RuntimeError("E-Mail ist nicht eingerichtet (SMTP_HOST fehlt)")
    port = int(os.getenv("SMTP_PORT", "587"))
    absender = os.getenv("SMTP_ABSENDER") or werkstatt_email

    nachricht = EmailMessage()
    nachricht["From"] = formataddr((werkstatt_name, absender))
    nachricht["To"] = an
    nachricht["Reply-To"] = werkstatt_email
    nachricht["Subject"] = betreff
    nachricht.set_content(text)
    for name, inhalt in anhaenge or []:
        nachricht.add_attachment(inhalt, maintype="application", subtype="pdf", filename=name)

    if os.getenv("SMTP_SSL") == "1":
        verbindung = smtplib.SMTP_SSL(host, port, timeout=30)
    else:
        verbindung = smtplib.SMTP(host, port, timeout=30)
        verbindung.starttls()
    with verbindung:
        benutzer = os.getenv("SMTP_BENUTZER")
        if benutzer:
            verbindung.login(benutzer, os.getenv("SMTP_PASSWORT", ""))
        verbindung.send_message(nachricht)
