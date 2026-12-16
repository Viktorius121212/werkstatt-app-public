# Demo auf dem Laptop – Schritt für Schritt

Für die Vorführung beim Pilotkunden: App läuft auf dem Lenovo, die KI über Bionic,
die Kundenseite kann man auf einem Handy im selben WLAN zeigen.

## 1. Vorher (zu Hause): Update holen

Im PyCharm-Terminal (unten), im Projektordner:

```
git pull
pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

Die Datenbank wird beim Start automatisch angepasst, deine Daten bleiben.
Der erste angelegte Nutzer jeder Werkstatt (bei den Testdaten: Hans) ist danach **Chef**.

Für die Demo lieber mit frischen, schönen Beispieldaten starten:

```
python -m app.zuruecksetzen
```

(löscht alles und legt die Beispieldaten neu an). Logins, Passwort jeweils `werkstatt123`:

| Wer | Login | Darf |
|---|---|---|
| Hans (Chef) | `meister@musterwerkstatt.de` | alles, auch Preisliste und Einstellungen |
| Tom (Mitarbeiter) | `tom@musterwerkstatt.de` | Aufträge und KVAs, Preisliste nur ansehen |
| Betreiber (du) | `betreiber@werkstatt-app.local` | zusätzlich „Fehlerprotokoll“ |

## 2. KI (Bionic) vorbereiten

1. Bionic starten, Modell **nemotron-3-nano-30b-a3b** laden, Server auf Port **1235** an.
2. Weil der Laptop knapp mit Speicher ist: vor der Demo andere Programme schließen
   (Browser-Tabs, PyCharm-Indexierung fertig laufen lassen).
3. Die App wartet bis zu 240 Sekunden auf die KI. Soll sie länger warten, vor dem Start in PowerShell:
   ```
   $env:KI_TIMEOUT = "300"
   ```
4. Einmal vorher einen KVA erstellen („aufwärmen“), dann ist das Modell geladen und die Demo schneller.

Antwortet die KI nicht, erstellt die App trotzdem einen Vorschlag (ohne KI) und zeigt
„Vorschlag ohne KI-Unterstützung erstellt, bitte prüfen“. Mit **„Nochmal mit KI erstellen“**
kann man es erneut versuchen. Was technisch los war, steht im Fehlerprotokoll (als Betreiber anmelden).

## 3. Handy im selben WLAN (Kundenseite zeigen)

Normalerweise ist die App nur auf dem Laptop selbst erreichbar. Damit das Handy sie öffnen kann:

**a) App so starten, dass andere Geräte drankommen** (statt des normalen Befehls):

```
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

**b) IP-Adresse des Laptops herausfinden** – in einem zweiten Terminal:

```
ipconfig
```

Bei „Drahtlos-LAN-Adapter WLAN“ steht z. B. `IPv4-Adresse . . . : 192.168.178.34`.

**c) Windows-Firewall öffnen:** Beim ersten Start mit `--host 0.0.0.0` fragt Windows meist
„Zugriff zulassen?“ → Haken bei **Private Netzwerke** → *Zugriff zulassen*.
Kommt keine Frage und das Handy lädt nicht: PowerShell **als Administrator** öffnen und eingeben:

```
New-NetFirewallRule -DisplayName "Werkstatt-App" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow -Profile Private
```

(Wichtig: Das WLAN muss in Windows als **privates** Netzwerk eingestellt sein, nicht als öffentliches.)

**d) Auf dem Handy** im Browser öffnen: `http://192.168.178.34:8000` (deine Adresse aus Schritt b).

**e) Kundenlink aufs Handy:** Damit im Kundenlink die Adresse des Laptops steht (und nicht
`127.0.0.1`, das kennt das Handy nicht), vor dem Start in PowerShell die Adresse aus Schritt b eintragen:

```
$env:BASIS_URL = "http://192.168.178.34:8000"
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Auf dem Laptop selbst weiter `http://127.0.0.1:8000` benutzen (nur dort geht der Mikrofon-Knopf).
Nach „An Kunden senden“ den Link z. B. per WhatsApp an dich selbst schicken und auf dem Handy öffnen.

Nach der Demo die Firewall-Regel wieder entfernen (PowerShell als Administrator):

```
Remove-NetFirewallRule -DisplayName "Werkstatt-App"
```

## 4. Mikrofon (Befund diktieren)

- Der runde Mikrofon-Knopf im Befund-Feld funktioniert in **Chrome und Edge** auf dem Laptop
  (Adresse `http://127.0.0.1:8000` oder `localhost`). Beim ersten Mal fragt der Browser, ob er das
  Mikrofon benutzen darf → *Zulassen*. Die Spracherkennung braucht Internet.
- Auf dem Handy über `http://192.168...` erlaubt der Browser das Mikrofon nicht (nur bei https).
  Dort ist der Knopf deshalb ausgeblendet → einfach das **Mikrofon der Handy-Tastatur** benutzen.
  Auf dem echten Server (https) geht der Knopf dann auch auf dem Handy.

## 4b. Preisliste importieren (Scans/Fotos)

- Excel, CSV und PDFs aus dem Werkstattprogramm gehen sofort.
- Für **Scans und Fotos** einmal Tesseract installieren (kostenlos, 5 Minuten):
  `docs/TESSERACT-ANLEITUNG.md`. Ohne Tesseract zeigt die App nur einen freundlichen Hinweis.

## 5. Vorschlag für den Ablauf

1. Als Hans anmelden, **Einstellungen**: Aussehen zeigen (Hell / Carbon / Automatisch),
   AW-Preis (z. B. 15,82 €) und Texte für KVA und Rechnung.
2. **+ Neuer Auftrag** mit Kennzeichen, FIN, Erstzulassung, Kundenadresse. Befund per Mikrofon diktieren.
3. **Kostenvoranschlag erstellen** → Entwurf prüfen. Oben steht immer „✓ Alles gespeichert · Uhrzeit“. Was nicht in der Preisliste steht, ist gelb
   markiert („Preis fehlt, bitte ergänzen“) → Preis eintragen. Arbeitszeit zwischen Std und AW umstellen.
4. **KVA als PDF** zeigen (Kopf mit Kundenadresse, FIN, Erstzulassung, „Es bediente Sie“).
5. **An Kunden senden** → Link aufs Handy → dort **Freigeben**. Auf dem Laptop springt die Seite
   von selbst auf „zugestimmt“ (kein F5 nötig).
6. **Rechnung erstellen** → PDF zeigen.
7. **Preisliste → importieren:** einen alten KVA als PDF reinziehen → Vorschau → Übernehmen.
8. **Auftragsliste:** Reiter Offen / Erledigt / Storniert / Papierkorb. Einen Test-Auftrag löschen
   → „Rückgängig“ zeigen.
9. Zweites Fenster als Tom (Mitarbeiter): sieht Änderungen live, darf aber Preisliste und
   Einstellungen nicht ändern.
