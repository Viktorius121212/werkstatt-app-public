# Bauplan fuer den "Container" der App (eine kleine, abgeschlossene Kiste mit
# Python + unserer App drin). docker compose baut ihn automatisch.
FROM python:3.13-slim

# Python soll keine .pyc-Dateien schreiben und Ausgaben sofort zeigen (fuer die Logs)
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Texterkennung fuer eingescannte Preislisten/KVAs (kostenlos, mit deutscher Sprache)
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-deu \
    && rm -rf /var/lib/apt/lists/*

# Erst nur die Bibliotheks-Listen kopieren und installieren.
# (Docker merkt sich diesen Schritt; bei Code-Aenderungen geht es dann schneller.)
COPY requirements.txt requirements-server.txt ./
RUN pip install --no-cache-dir -r requirements-server.txt

# Dann den eigentlichen Code
COPY app ./app

# Nicht als "root" (Chef-Benutzer) laufen, sondern als einfacher Benutzer
RUN useradd --create-home werkstatt
USER werkstatt

EXPOSE 8000
# --proxy-headers: Caddy sagt uns, dass der Besucher HTTPS benutzt hat
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*"]
