# Tesseract installieren (Texterkennung für Scans und Fotos)

Tesseract ist ein **kostenloses** Programm, das Text in Bildern erkennt.
Die Werkstatt-App braucht es nur, wenn du beim **Preisliste-Import** einen
**Scan** (Bild-PDF) oder ein **Foto** reinziehst. Excel, CSV und normale PDFs
(aus einem Werkstattprogramm) gehen auch ohne.

Es läuft komplett auf deinem Rechner: keine Kosten pro Bild, nichts geht ins Internet.

Fehlt Tesseract, zeigt die App eine freundliche Meldung und stürzt nicht ab.

---

## Windows (Lenovo-Laptop): Schritt für Schritt

### 1. Installer herunterladen

1. Im Browser öffnen: <https://github.com/UB-Mannheim/tesseract/wiki>
2. Dort unter **„The latest installers can be downloaded here“** auf die Datei klicken,
   die so ähnlich heißt wie `tesseract-ocr-w64-setup-5.5.x.exe` (64 bit).
3. Die Datei landet im Ordner **Downloads**.

### 2. Installieren (WICHTIG: Deutsch ankreuzen)

1. Doppelklick auf `tesseract-ocr-w64-setup-....exe`.
   Fragt Windows „Möchten Sie zulassen …?“ → **Ja**.
2. Sprache des Installers: egal (English) → **OK** → **Next** → **I Agree**.
3. „Choose Users“: **Install for anyone using this computer** → **Next**.
4. **„Choose Components“** – hier aufpassen:
   - auf das **+** vor **„Additional language data (download)“** klicken
   - in der Liste **„German“** ankreuzen ✅ (nicht „German (Fraktur)“)
   - → **Next**
5. Ordner **nicht ändern**. Er muss so heißen:

   ```
   C:\Program Files\Tesseract-OCR
   ```

   → **Next** → **Install** → warten → **Next** → **Finish**.

Fertig. Die App findet Tesseract in diesem Ordner von selbst.
Du musst nichts in PATH oder `.env` eintragen.

### 3. Prüfen, ob es geklappt hat

PowerShell öffnen (Windows-Taste, `powershell` tippen, Enter) und eingeben:

```powershell
& "C:\Program Files\Tesseract-OCR\tesseract.exe" --list-langs
```

Richtig ist eine Liste, in der **`deu`** steht, z. B.:

```
List of available languages in "C:\Program Files\Tesseract-OCR/tessdata/" (3):
deu
eng
osd
```

Steht da kein `deu` → siehe „Deutsch fehlt“ unten.

### 4. App neu starten

Im PyCharm-Terminal die laufende App mit **Strg + C** stoppen und wieder starten:

```powershell
python -m uvicorn app.main:app --reload
```

Dann: **Preisliste → „📥 Preisliste importieren“ → Scan oder Foto reinziehen.**
Eine Seite dauert etwa 5–15 Sekunden.

---

## Wenn etwas nicht klappt

**Meldung „… braucht der Rechner das kostenlose Programm Tesseract …“**
→ Tesseract ist nicht im Standardordner. Entweder neu installieren (Schritt 2, Ordner nicht ändern)
oder der App den Pfad sagen. Dazu im PyCharm-Terminal die App stoppen (**Strg + C**) und
so starten (Beispiel, deinen echten Ordner eintragen):

```powershell
$env:TESSERACT_PFAD="D:\Programme\Tesseract-OCR\tesseract.exe"
python -m uvicorn app.main:app --reload
```

**Meldung „… installiert, aber ohne deutsche Sprache“ (Deutsch fehlt)**
→ Entweder den Installer nochmal starten und bei „Choose Components“ **German** ankreuzen,
oder von Hand nachrüsten:

1. Diese Datei herunterladen:
   <https://github.com/tesseract-ocr/tessdata/raw/main/deu.traineddata>
2. In diesen Ordner kopieren (Windows fragt nach Admin-Rechten → **Fortsetzen**):

   ```
   C:\Program Files\Tesseract-OCR\tessdata
   ```

3. App neu starten.

**Das Ergebnis ist voller Fehler**
→ Foto gerader und heller machen (kein Schatten, Blatt ganz im Bild, nicht schräg).
Am besten klappt ein Scan mit 300 dpi. Die Vorschau zeigt alles vor dem Übernehmen.
Dort Preise und Artikelnummern prüfen und korrigieren.

---

## Server (Linux, später bei Hetzner)

```bash
sudo apt install tesseract-ocr tesseract-ocr-deu
```

Im Docker-Container erledigt das das `Dockerfile` schon.
