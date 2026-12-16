"""
Die KI: macht aus dem Befund-Text einen VORSCHLAG fuer die KVA-Positionen.

Bild dazu: Die KI ist der Azubi, der in der Preisliste die passenden
Zeilen ankreuzt und die Arbeitszeit schaetzt. Preise schreibt er NICHT hin –
die holt das Programm spaeter selbst aus der Preisliste (siehe kva.py).

Ein Vorschlag sieht so aus (ein normales Python-Dict):
    {
        "teile":  [{"preisposition_id": 1, "menge": 1}],
        "arbeit": [{"bezeichnung": "Bremsbelaege vorne wechseln", "stunden": 1.0}],
        "fehlt":  [{"bezeichnung": "Spurstangenkopf links", "art": "teil"}],
    }
"fehlt" = laut Befund noetig, steht aber nicht in der Preisliste. Daraus wird
eine Zeile "Preis fehlt, bitte ergaenzen" (siehe kva.py).

Einstellungen (Umgebungsvariablen, sonst gelten die Standardwerte):
    KI_URL     Adresse der OpenAI-kompatiblen API   (Standard: Bionic auf dem Laptop)
    KI_MODELL  Name des Modells
    KI_AKTIV   "0" schaltet die KI ab -> es wird nur die Stichwortsuche benutzt
    KI_SCHLUESSEL  API-Schluessel, falls der Anbieter einen verlangt (lokal nicht noetig)
    KI_TIMEOUT     so viele Sekunden warten wir hoechstens auf die Antwort (Standard 240,
                   lokale Modelle auf dem Laptop brauchen manchmal lange)
"""

import json
import re
import os
import traceback
import urllib.error
import urllib.request

from app import fehlerprotokoll

KI_URL = os.getenv("KI_URL", "http://localhost:1235/v1")
KI_MODELL = os.getenv("KI_MODELL", "nemotron-3-nano-30b-a3b")
KI_AKTIV = os.getenv("KI_AKTIV", "1") == "1"
KI_SCHLUESSEL = os.getenv("KI_SCHLUESSEL", "")
KI_TIMEOUT_SEKUNDEN = int(os.getenv("KI_TIMEOUT", "240"))


def preisliste_als_text(preisliste) -> str:
    """Macht aus der Preisliste kurze Textzeilen, die die KI lesen kann."""
    return "\n".join(f"{p.id}: {p.bezeichnung} ({p.einheit})" for p in preisliste) or "(leer)"


def baue_anweisung(befund: str, preisliste) -> str:
    """Der Text, den wir der KI schicken. Bewusst kurz: lokale Modelle auf dem
    Laptop haben wenig Speicher, und jedes Wort kostet Rechenzeit."""
    return f"""Erstelle aus dem Befund einer Kfz-Werkstatt einen Kostenvoranschlag.

Befund:
{befund}

Preisliste (id: Bezeichnung):
{preisliste_als_text(preisliste)}

Antworte NUR mit JSON, ohne weiteren Text:
{{"teile": [{{"preisposition_id": 1, "menge": 1}}],
 "arbeit": [{{"bezeichnung": "Bremsbeläge vorne wechseln", "stunden": 1.0}}],
 "fehlt": [{{"bezeichnung": "Teil, das nicht in der Preisliste steht", "art": "teil"}}]}}

Regeln: Teile nur mit id aus der Preisliste, keine Preise. Benötigte Teile, die nicht
in der Preisliste stehen, unter "fehlt". Arbeitszeit realistisch in Stunden schätzen.
"""


def json_aus_antwort(text: str) -> dict:
    """Schneidet das JSON aus der KI-Antwort heraus.

    Manche Modelle schreiben vorher noch "Gedanken" oder ```json ... ```.
    Wir nehmen einfach alles von der ersten { bis zur letzten }.
    """
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)  # "Gedanken" weg, falls doch welche kommen
    anfang = text.find("{")
    ende = text.rfind("}")
    if anfang == -1 or ende == -1:
        raise ValueError("Kein JSON in der KI-Antwort gefunden")
    return json.loads(text[anfang:ende + 1])


def frage_ki(befund: str, preisliste) -> dict:
    """Schickt den Befund an die KI (Bionic, spaeter Claude) und gibt den Vorschlag zurueck.

    Schneller: Wir bitten das Modell, ohne langes "Nachdenken" (Reasoning) zu antworten
    ("/no_think" + enable_thinking=false). Kennt der KI-Server diese Einstellung nicht
    und meldet einen Fehler, fragen wir einfach noch einmal ganz normal.
    """
    nachricht = baue_anweisung(befund, preisliste)
    schnell = {
        "messages": [{"role": "system", "content": "/no_think"},
                     {"role": "user", "content": nachricht}],
        "chat_template_kwargs": {"enable_thinking": False},
    }
    normal = {"messages": [{"role": "user", "content": nachricht}]}
    try:
        text = ki_anfrage(schnell)
    except urllib.error.HTTPError as fehler:
        if fehler.code not in (400, 422):
            raise
        text = ki_anfrage(normal)
    return json_aus_antwort(text)


def ki_anfrage(teil: dict) -> str:
    anfrage = {
        "model": KI_MODELL,
        "temperature": 0.2,  # wenig "Kreativitaet", wir wollen verlaessliche Antworten
        "max_tokens": 2000,  # Obergrenze fuer die Antwortlaenge (spart Speicher und Zeit)
        **teil,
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
    return daten["choices"][0]["message"].get("content") or ""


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
            # Nur ins Fehlerprotokoll, die Werkstatt sieht eine freundliche Meldung
            fehlerprotokoll.merken("KI", f"KI nicht erreichbar oder Antwort unbrauchbar: {fehler!r}",
                                   traceback.format_exc())
    return vorschlag_ohne_ki(befund, preisliste), "ohne_ki"


def hole_ki():
    """Fuer FastAPI: liefert die Funktion, die Vorschlaege macht.

    In den Tests wird das durch eine Fake-KI ersetzt (siehe tests/test_kva.py).
    """
    return erstelle_vorschlag
