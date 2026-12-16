// "An Kunden senden": Auswahl, WIE der Kunde den KVA bekommt.
//
// Bild dazu: Der Brief ist fertig, jetzt die Frage "Post, Fax oder persoenlich abgeben?".
// Erst wenn ein Weg gewaehlt ist, gilt der KVA als gesendet (Server: /meister/kva/<id>/senden).
// Danach: WhatsApp oeffnen / Link kopieren / QR-Code zeigen / E-Mail ist raus.

(() => {
  const dialog = document.getElementById("senden-dialog");
  if (!dialog) return;
  const kvaId = dialog.dataset.kvaId;
  const fehlerKasten = document.getElementById("senden-fehler");
  // Handy/Tablet: WhatsApp direkt im selben Fenster oeffnen (springt in die App)
  const istHandy = window.matchMedia("(pointer: coarse)").matches;

  // kva.js ruft das auf, wenn alle Pruefungen vor dem Senden ok sind
  window.sendenDialogOeffnen = () => {
    fehlerKasten.hidden = true;
    dialog.showModal();
  };
  for (const knopf of document.querySelectorAll(".senden-oeffnen")) {
    knopf.addEventListener("click", window.sendenDialogOeffnen);
  }

  function fehlerZeigen(text) {
    if (dialog.open) {
      fehlerKasten.textContent = text;
      fehlerKasten.hidden = false;
    } else {
      alert(text);
    }
  }

  async function senden(weg, knopf) {
    // WhatsApp am PC: Fenster SOFORT oeffnen (beim Klick), sonst blockiert der Browser es
    let fenster = null;
    if (weg === "whatsapp" && !istHandy) fenster = window.open("", "_blank");

    const daten = {weg};
    const standFeld = document.getElementById("stand-feld");
    if (standFeld) daten.stand = Number(standFeld.value);
    if (weg === "email") {
      daten.an = document.getElementById("senden-email").value.trim();
      if (!daten.an.includes("@")) {
        fehlerZeigen("Bitte die E-Mail-Adresse des Kunden eintragen.");
        return;
      }
    }
    // Warten, bis die letzten Aenderungen gespeichert sind (kva.js)
    if (window.allesGespeichert) {
      try { await window.allesGespeichert(); } catch { if (fenster) fenster.close(); return; }
      if (standFeld) daten.stand = Number(standFeld.value);
    }

    for (const k of document.querySelectorAll(".senden-weg")) k.disabled = true;
    const vorher = knopf.innerHTML;
    knopf.textContent = weg === "email" ? "E-Mail wird verschickt …" : "Wird gesendet …";
    let antwort, info;
    try {
      antwort = await fetch(`/meister/kva/${kvaId}/senden`, {
        method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(daten)});
      info = await antwort.json();
    } catch {
      info = {detail: "Keine Verbindung zum Server. Bitte nochmal versuchen."};
    }
    if (!antwort || !antwort.ok) {
      if (fenster) fenster.close();
      for (const k of document.querySelectorAll(".senden-weg")) k.disabled = false;
      knopf.innerHTML = vorher;
      fehlerZeigen(typeof info.detail === "string" ? info.detail : "Senden hat nicht geklappt.");
      return;
    }
    // Ab hier ist der KVA gesendet: die Seite darf ohne Rueckfrage neu laden
    window.sendenFertig = true;

    let ziel = info.ziel;
    if (weg === "whatsapp") {
      if (fenster) {
        fenster.location.href = info.whatsapp;
      } else {
        location.href = info.whatsapp;  // Handy: springt in WhatsApp
        return;
      }
    }
    if (weg === "link") {
      let kopiert = false;
      try { await navigator.clipboard.writeText(info.link); kopiert = true; } catch { /* zeigt den Link dann zum Kopieren */ }
      if (kopiert) ziel += "&kopiert=1";
    }
    location.href = ziel;
  }

  for (const knopf of document.querySelectorAll(".senden-weg")) {
    knopf.addEventListener("click", (ereignis) => {
      ereignis.preventDefault();  // Links (WhatsApp) erst nach dem Vermerk oeffnen
      senden(knopf.dataset.weg, knopf);
    });
  }
})();
