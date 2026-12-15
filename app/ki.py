"""
Die KI: macht aus dem Befund-Text einen VORSCHLAG fuer die KVA-Positionen.

Bild dazu: Die KI ist der Azubi, der in der Preisliste die passenden
Zeilen ankreuzt und die Arbeitszeit schaetzt. Preise schreibt er NICHT hin –
die holt das Programm spaeter selbst aus der Preisliste (siehe kva.py).

Ein Vorschlag sieht so aus (ein normales Python-Dict):
    {
        "teile":  [{"preisposition_id": 1, "menge": 1}],
        "arbeit": [{"bezeichnung": "Bremsbelaege vorne wechseln", "stunden": 1.0}],
    }

Einstellungen (Umgebungsvariablen, sonst gelten die Standardwerte):
    KI_URL     Adresse der OpenAI-kompatiblen API   (Standard: Bionic auf dem Laptop)
    KI_MODELL  Name des Modells
    KI_AKTIV   "0" schaltet die KI ab -> es wird nur die Stichwortsuche benutzt
    KI_SCHLUESSEL  API-Schluessel, falls der Anbieter einen verlangt (lokal nicht noetig)
"""

import json
import os
import urllib.request

KI_URL = os.getenv("KI_URL", "http://localhost:1235/v1")
KI_MODELL = os.getenv("KI_MODELL", "nemotron-3-nano-30b-a3b")
KI_AKTIV = os.getenv("KI_AKTIV", "1") == "1"
KI_SCHLUESSEL = os.getenv("KI_SCHLUESSEL", "")
KI_TIMEOUT_SEKUNDEN = 120


def preisliste_als_text(preisliste) -> str:
    """Macht aus der Preisliste ein paar Textzeilen, die die KI lesen kann."""
    zeilen = []
    for p in preisliste:
        zeilen.append(f"id={p.id}: {p.bezeichnung} (pro {p.einheit})")
    return "\n".join(zeilen)


def baue_anweisung(befund: str, preisliste) -> str:
    """Der Text, den wir der KI schicken."""
    return f"""Du bist Kfz-Meister und erstellst einen Kostenvoranschlag.

Befund des Mechanikers:
{befund}

Preisliste der Werkstatt (NUR diese Teile verwenden):
{preisliste_als_text(preisliste)}

Antworte NUR mit JSON in genau dieser Form, ohne weiteren Text:
{{"teile": [{{"preisposition_id": 1, "menge": 1}}],
  "arbeit": [{{"bezeichnung": "kurze Beschreibung der Arbeit", "stunden": 1.0}}]}}

Regeln:
- Nimm nur Teile aus der Preisliste, die zum Befund passen. Keine Preise angeben.
- Schaetze die Arbeitszeit realistisch in Stunden (z. B. 0.5, 1.0, 1.5).
"""


def json_aus_antwort(text: str) -> dict:
    """Schneidet das JSON aus der KI-Antwort heraus.

    Manche Modelle schreiben vorher noch "Gedanken" oder ```json ... ```.
    Wir nehmen einfach alles von der ersten { bis zur letzten }.
    """
    anfang = text.find("{")
    ende = text.rfind("}")
    if anfang == -1 or ende == -1:
        raise ValueError("Kein JSON in der KI-Antwort gefunden")
    return json.loads(text[anfang:ende + 1])


def frage_ki(befund: str, preisliste) -> dict:
    """Schickt den Befund an die KI (Bionic, spaeter Claude) und gibt den Vorschlag zurueck."""
    anfrage = {
        "model": KI_MODELL,
        "messages": [{"role": "user", "content": baue_anweisung(befund, preisliste)}],
        "temperature": 0.2,  # wenig "Kreativitaet", wir wollen verlaessliche Antworten
    }
    kopfzeilen = {"Content-Type": "application/json"}
    if KI_SCHLUESSEL:
        kopfzeilen["Authorization"] = f"Bearer {KI_SCHLUESSEL}"
    request = urllib.request.Request(
        KI_URL.rstrip("/") + "/chat/completions",
        data=json.dumps(anfrage).encode("utf-8"),
        headers=kopfzeilen,
    )
    with urllib.request.urlopen(request, timeout=KI_TIMEOUT_SEKUNDEN) as antwort:
        daten = json.loads(antwort.read())
    text = daten["choices"][0]["message"]["content"]
    return json_aus_antwort(text)


def ohne_umlaute(text: str) -> str:
    """Kleinschreiben und Umlaute ersetzen, damit "Beläge" und "Belaege" gleich aussehen."""
    text = text.lower()
    for umlaut, ersatz in [("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")]:
        text = text.replace(umlaut, ersatz)
    return text


def vorschlag_ohne_ki(befund: str, preisliste) -> dict:
    """Ersatz, wenn keine KI laeuft: einfache Stichwortsuche.

    Kommt ein Wort aus der Preisliste (z. B. "Bremsbeläge") im Befund vor,
    wird das Teil vorgeschlagen. Arbeitszeit: pauschal 1 Stunde.
    Der Meister korrigiert den Entwurf danach sowieso.
    """
    befund_klein = ohne_umlaute(befund)
    teile = []
    for p in preisliste:
        hauptwort = ohne_umlaute(p.bezeichnung.split()[0])  # "Bremsbeläge vorne" -> "bremsbelaege"
        if hauptwort in befund_klein:
            teile.append({"preisposition_id": p.id, "menge": 1})
    return {"teile": teile, "arbeit": [{"bezeichnung": "Arbeitszeit laut Befund", "stunden": 1.0}]}


def erstelle_vorschlag(befund: str, preisliste) -> tuple[dict, str]:
    """Fragt die KI. Klappt das nicht, nimmt es die Stichwortsuche.

    Gibt (vorschlag, quelle) zurueck, quelle ist "ki" oder "ohne_ki".
    """
    if KI_AKTIV:
        try:
            return frage_ki(befund, preisliste), "ki"
        except Exception as fehler:  # KI aus, Zeitueberschreitung, kaputtes JSON ...
            print(f"KI nicht erreichbar oder Antwort unbrauchbar: {fehler}")
    return vorschlag_ohne_ki(befund, preisliste), "ohne_ki"


def hole_ki():
    """Fuer FastAPI: liefert die Funktion, die Vorschlaege macht.

    In den Tests wird das durch eine Fake-KI ersetzt (siehe tests/test_kva.py).
    """
    return erstelle_vorschlag
