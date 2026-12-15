# Server einrichten bei Hetzner (Schritt für Schritt, für Windows)

Bild dazu: Der Server ist ein Computer in einem Rechenzentrum, den du mietest.
Du steuerst ihn nur über Textbefehle aus der PowerShell. Darauf laufen drei
„Kisten“ (Container): die **Datenbank**, die **App** und **Caddy**, der
Pförtner, der sich automatisch um HTTPS (das Schloss im Browser) kümmert.

> **Wichtig:** Alles, was in einem grauen Kasten steht, tippst (oder kopierst)
> du genau so ein und drückst **Enter**. Wo `DEINE-IP` steht, setzt du die
> IP-Adresse deines Servers ein (z. B. `91.98.12.34`).

Dauer: etwa 1 Stunde. Kosten: der kleinste Server reicht für den Test.

---

## Schritt 1: Schlüssel für die Anmeldung erstellen (auf deinem Laptop)

Statt mit Passwort meldest du dich mit einem Schlüssel an. Das ist sicherer.

1. Windows-Taste drücken, **PowerShell** tippen, öffnen.
2. Eingeben:
   ```
   ssh-keygen -t ed25519
   ```
3. Dreimal **Enter** drücken (Speicherort und „passphrase“ einfach leer lassen
   oder ein Passwort für den Schlüssel ausdenken).
4. Den öffentlichen Teil anzeigen:
   ```
   type $env:USERPROFILE\.ssh\id_ed25519.pub
   ```
5. Die ganze Zeile, die mit `ssh-ed25519` beginnt, markieren und kopieren.
   (Das ist das „Schloss“, das du gleich bei Hetzner einbaust. Der „Schlüssel“
   bleibt auf deinem Laptop und wird nie weitergegeben.)

## Schritt 2: Server bei Hetzner mieten

1. Auf https://console.hetzner.com anmelden (Konto anlegen, falls noch nicht da).
2. **Neues Projekt** anlegen, z. B. „Werkstatt-App“, öffnen.
3. **Server hinzufügen**:
   - Standort: **Falkenstein** oder **Nürnberg** (Deutschland, wichtig für Datenschutz)
   - Image: **Ubuntu 24.04**
   - Typ: **Shared vCPU, x86**, der kleinste (z. B. **CX23**). Später kann man vergrößern.
   - **SSH-Key**: „SSH-Key hinzufügen“ → die kopierte Zeile aus Schritt 1 einfügen.
   - **Backups**: einschalten (kostet ein paar Cent extra, Hetzner sichert dann täglich den ganzen Server).
   - Name: `werkstatt`
4. **Erstellen & kaufen**. Nach ca. 1 Minute steht oben die **IPv4-Adresse**. Notieren.

## Schritt 3: Firewall (nur die nötigen Türen öffnen)

In der Hetzner-Konsole: **Firewalls → Firewall erstellen**:

| Richtung | Protokoll | Port | Wofür |
|---|---|---|---|
| Eingehend | TCP | 22 | Anmeldung per PowerShell (SSH) |
| Eingehend | TCP | 80 | HTTP (wird automatisch auf HTTPS umgeleitet) |
| Eingehend | TCP | 443 | HTTPS |
| Eingehend | UDP | 443 | HTTPS (schnellere Variante) |

Unten bei **Anwenden auf** deinen Server `werkstatt` auswählen → **Erstellen**.

## Schritt 4: Domain auf den Server zeigen lassen

Beim Anbieter, bei dem `zorion.tech` registriert ist, in die **DNS-Einstellungen**:

- Neuer Eintrag, Typ **A**
- Name / Host: `app`
- Wert / Ziel: `DEINE-IP`
- TTL: Standard lassen

Das kann ein paar Minuten bis Stunden dauern. Prüfen in PowerShell:
```
nslookup app.zorion.tech
```
Wenn unter „Address“ deine IP steht, passt es.

## Schritt 5: Mit dem Server verbinden

In PowerShell:
```
ssh root@DEINE-IP
```
Beim ersten Mal kommt eine Frage „Are you sure you want to continue connecting?“
→ `yes` tippen, Enter. Jetzt siehst du `root@werkstatt:~#`. Alles, was du ab
jetzt tippst, passiert **auf dem Server**. Mit `exit` kommst du wieder raus.

## Schritt 6: Server aktualisieren und Docker installieren

```
apt update && apt upgrade -y
```
(Falls ein lila Fenster mit Fragen kommt: einfach **Enter** drücken.)

Docker installieren (das offizielle Skript von Docker):
```
curl -fsSL https://get.docker.com | sh
```
Prüfen:
```
docker compose version
```
Es sollte eine Versionsnummer erscheinen.

## Schritt 7: Code auf den Server holen

Das Repository ist privat, darum braucht der Server einen **Lese-Zugang**:

1. Auf GitHub (im Browser): Profilbild → **Settings** → ganz unten
   **Developer settings** → **Personal access tokens** → **Fine-grained tokens**
   → **Generate new token**.
2. Name: `server-werkstatt`, Ablauf: z. B. 1 Jahr.
   **Repository access**: *Only select repositories* → `werkstatt-app`.
   **Permissions** → *Repository permissions* → **Contents: Read-only**.
3. **Generate token**, den Token (beginnt mit `github_pat_`) kopieren.

Auf dem Server:
```
git clone https://github.com/Viktorius121212/werkstatt-app.git
```
- Username: `Viktorius121212`
- Password: den Token einfügen (in PowerShell mit **Rechtsklick**). Es wird nichts angezeigt, das ist normal. Enter.

Damit Git sich den Token für spätere Updates merkt:
```
cd werkstatt-app
git config credential.helper store
```

## Schritt 8: Einstellungen (.env) anlegen

```
cp .env.example .env
openssl rand -hex 16
```
Der zweite Befehl zeigt ein zufälliges Passwort (32 Zeichen). Markieren und
kopieren (in PowerShell: markieren, dann Rechtsklick).

Datei bearbeiten:
```
nano .env
```
- Bei `POSTGRES_PASSWORT=` das zufällige Passwort einsetzen.
- `DOMAIN` und `BASIS_URL` stimmen schon (`app.zorion.tech`).
- Alles andere erstmal so lassen.

Speichern: **Strg + O**, **Enter**. Beenden: **Strg + X**.

## Schritt 9: Starten

```
docker compose up -d --build
```
Beim ersten Mal dauert das 1–3 Minuten. Danach prüfen:
```
docker compose ps
```
Alle drei (`db`, `app`, `caddy`) sollten „Up“ bzw. „running“ zeigen.

Im Browser: **https://app.zorion.tech** → die Anmeldeseite mit Schloss-Symbol.
(Falls noch kein Schloss: 1–2 Minuten warten, Caddy holt das Zertifikat.)

## Schritt 10: Erste Werkstatt und Login anlegen

```
docker compose exec app python -m app.verwaltung werkstatt
```
Fragen beantworten (Name, E-Mail, Login-E-Mail, Passwort). Danach im Browser
anmelden und unter **Einstellungen** Adresse, Steuernummer und Bank eintragen
(sonst geht keine Rechnung), unter **Preisliste** die Preise.

Weitere Befehle:
```
docker compose exec app python -m app.verwaltung liste
docker compose exec app python -m app.verwaltung nutzer
docker compose exec app python -m app.verwaltung passwort
```

---

## Später: Updates einspielen

Wenn es neuen Code auf GitHub gibt:
```
ssh root@DEINE-IP
cd werkstatt-app
git pull
docker compose up -d --build
```

## Datensicherung (Backup)

Zusätzlich zu den Hetzner-Backups eine Sicherung nur der Datenbank:
```
cd ~/werkstatt-app
docker compose exec -T db pg_dump -U werkstatt werkstatt > backup-$(date +%F).sql
```
Auf deinen Laptop holen (in PowerShell **auf dem Laptop**, nicht auf dem Server):
```
scp root@DEINE-IP:~/werkstatt-app/backup-*.sql .
```

## Wenn etwas nicht geht

| Problem | Befehl / Lösung |
|---|---|
| Was macht die App gerade? | `docker compose logs -f app` (beenden mit Strg + C) |
| Kein HTTPS / Zertifikat | `docker compose logs caddy` – meist zeigt die Domain (Schritt 4) noch nicht auf den Server |
| Alles neu starten | `docker compose restart` |
| Server neu gestartet | Nichts tun, die Container starten von selbst |

## E-Mail-Versand einschalten (wenn es so weit ist)

1. Bei **Brevo** ein Konto anlegen, unter *Senders & Domains* die Domain
   `zorion.tech` hinzufügen und die angezeigten DNS-Einträge beim Domain-Anbieter
   eintragen (damit Mails nicht im Spam landen).
2. Unter *SMTP & API* einen **SMTP-Schlüssel** erzeugen.
3. Auf dem Server `nano .env` und eintragen:
   ```
   SMTP_HOST=smtp-relay.brevo.com
   SMTP_PORT=587
   SMTP_BENUTZER=<Login aus Brevo, steht bei SMTP>
   SMTP_PASSWORT=<der SMTP-Schlüssel>
   SMTP_ABSENDER=kva@zorion.tech
   ```
4. `docker compose up -d` – fertig. In der App erscheint jetzt „Per E-Mail senden“.
   Absendername ist der Name der Werkstatt, Antworten gehen an die E-Mail der Werkstatt.

## Gut zu wissen

- **Neue Datenbank-Spalten:** Die App legt beim Start fehlende *Tabellen* an,
  aber keine neuen *Spalten* in bestehenden Tabellen. Solange nur getestet wird,
  ist das egal. Bevor echte Kundendaten drin sind, bauen wir dafür
  „Migrationen“ ein (Werkzeug Alembic).
- **E-Rechnung:** Für Privatkunden reicht das PDF. Für Firmenkunden wird die
  E-Rechnung (XRechnung/ZUGFeRD) ab 2027/2028 schrittweise Pflicht. Das wäre ein
  späterer Baustein.
- **Rechtstexte** (Impressum, Datenschutz, AV-Vertrag mit den Werkstätten)
  vor dem Verkauf an fremde Werkstätten anwaltlich prüfen lassen.
