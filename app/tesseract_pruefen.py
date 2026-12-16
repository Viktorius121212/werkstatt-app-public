"""
Prueft, ob die Texterkennung (Tesseract) fuer Scans und Fotos bereit ist.

Aufruf im PyCharm-Terminal (im Projektordner):
    python -m app.tesseract_pruefen

Zeigt, wo gesucht wurde, was gefunden wurde und was noch fehlt.
"""

import os

from app import preisliste_import as pi


def main() -> None:
    print("Texterkennung (Tesseract) pruefen\n")
    try:
        import pytesseract  # noqa: F401
        print("[OK]     Python-Paket pytesseract ist installiert")
    except ImportError:
        print("[FEHLT]  Python-Paket pytesseract")
        print("         -> pip install -r requirements.txt  (danach App neu starten)")

    print("\nGesucht an diesen Stellen:")
    for ort in pi.tesseract_kandidaten():
        print(f"  {'[DA]   ' if os.path.isfile(ort) else '[nicht]'} {ort}")

    pfad = pi.tesseract_pfad()
    if not pfad:
        print("\n[FEHLT]  tesseract.exe wurde nicht gefunden.")
        print("         Im Windows-Explorer nach 'tesseract.exe' suchen und den Pfad so eintragen:")
        print('         in die Datei .env im Projektordner:  TESSERACT_PFAD=C:\\...\\tesseract.exe')
        print("         Anleitung: docs/TESSERACT-ANLEITUNG.md")
        return
    print(f"\n[OK]     Benutzt wird: {pfad}")
    try:
        sprachen = pi.tesseract_sprachen(pfad)
    except Exception as fehler:  # z. B. Datei kaputt / keine Rechte
        print(f"[FEHLER] Tesseract laesst sich nicht starten: {fehler}")
        return
    print(f"         Sprachen: {', '.join(sprachen) or '(keine)'}")
    if "deu" in sprachen:
        print("[OK]     Deutsch ist dabei. Scans und Fotos koennen gelesen werden.")
    else:
        print("[FEHLT]  Deutsch (deu). Abschnitt 'Deutsch fehlt' in docs/TESSERACT-ANLEITUNG.md")


if __name__ == "__main__":
    main()
