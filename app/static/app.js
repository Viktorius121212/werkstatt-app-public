// Kleine Helfer fuer alle Seiten:
//   1) Mikrofon-Knopf beim Befund (Spracherkennung des Browsers)
//   2) Live-Aktualisierung: Seite laedt sich neu, wenn sich etwas geaendert hat
//   3) Ladeanzeige bei Knoepfen, die laenger dauern ("Kostenvoranschlag wird erstellt …")

// --- 1) Mikrofon: Diktieren statt Tippen -----------------------------------------
// Klappt in Chrome und Edge (Windows, Android). Firefox kann es nicht -> Knopf bleibt versteckt.
// Der Browser erlaubt das Mikrofon nur auf sicheren Seiten (https oder localhost).
(() => {
  const Erkennung = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Erkennung || !window.isSecureContext) return;  // nicht unterstuetzt: Knopf bleibt versteckt

  for (const kasten of document.querySelectorAll(".diktat")) {
    const feld = kasten.querySelector("textarea");
    const knopf = kasten.querySelector(".mikro");
    const status = kasten.parentElement.querySelector(".diktat-status");
    if (!feld || !knopf) continue;
    knopf.hidden = false;

    let erkennung = null;
    let textVorher = "";

    function zeige(text) { if (status) status.textContent = text; }

    function stopp() {
      if (erkennung) erkennung.stop();
    }

    knopf.addEventListener("click", () => {
      if (erkennung) { stopp(); return; }
      erkennung = new Erkennung();
      erkennung.lang = "de-DE";
      erkennung.continuous = true;      // weiter zuhoeren, auch bei kurzen Pausen
      erkennung.interimResults = true;  // schon waehrend des Sprechens anzeigen
      textVorher = feld.value.trim();

      erkennung.onresult = (ereignis) => {
        let fertig = "", vorlaeufig = "";
        for (let i = 0; i < ereignis.results.length; i++) {
          const stueck = ereignis.results[i][0].transcript;
          if (ereignis.results[i].isFinal) fertig += stueck; else vorlaeufig += stueck;
        }
        const neu = (fertig + vorlaeufig).trim();
        feld.value = (textVorher ? textVorher + " " : "") + neu;
        feld.dispatchEvent(new Event("input", {bubbles: true}));
      };
      erkennung.onstart = () => {
        knopf.classList.add("hoert");
        knopf.setAttribute("aria-label", "Diktat beenden");
        zeige("🎙 Ich höre zu … Zum Beenden nochmal auf das Mikrofon tippen.");
      };
      erkennung.onerror = (ereignis) => {
        if (ereignis.error === "not-allowed" || ereignis.error === "service-not-allowed") {
          zeige("Das Mikrofon ist im Browser nicht erlaubt. Bitte oben in der Adresszeile freigeben.");
        } else if (ereignis.error === "no-speech") {
          zeige("Nichts gehört. Bitte nochmal versuchen.");
        } else {
          zeige("Diktieren klappt gerade nicht. Bitte tippen oder das Mikrofon der Handy-Tastatur benutzen.");
        }
      };
      erkennung.onend = () => {
        knopf.classList.remove("hoert");
        knopf.setAttribute("aria-label", "Befund diktieren");
        if (status && status.textContent.startsWith("🎙")) zeige("");
        erkennung = null;
      };
      erkennung.start();
    });

    // Beim Abschicken des Formulars Diktat beenden
    feld.form && feld.form.addEventListener("submit", stopp);
  }
})();


// --- 2) Live-Aktualisierung -----------------------------------------------------
// Ein Element mit data-live-url="/meister/..." und data-zustand="..." fragt alle 5 Sekunden
// den aktuellen Zustand ab. Ist er anders, laedt die Seite neu - ausser man tippt gerade
// etwas, dann erscheint nur ein Hinweis (damit nichts Getipptes verloren geht).
(() => {
  const merker = document.querySelector("[data-live-url]");
  if (!merker) return;
  const adresse = merker.dataset.liveUrl;
  const zustand = merker.dataset.zustand;
  let getippt = false;
  document.addEventListener("input", (e) => { if (e.target.matches("textarea, input")) getippt = true; });

  async function pruefen() {
    if (document.hidden) return;  // Tab nicht sichtbar: nicht unnoetig fragen
    try {
      const antwort = await fetch(adresse, {headers: {"Accept": "application/json"}});
      if (!antwort.ok) return;
      const neu = (await antwort.json()).zustand;
      if (neu === zustand) return;
      if (getippt) {
        const hinweis = document.getElementById("live-hinweis");
        if (hinweis) hinweis.hidden = false;
      } else {
        location.reload();
      }
    } catch (e) { /* kurz kein Netz: beim naechsten Mal wieder */ }
  }
  setInterval(pruefen, 5000);
  document.addEventListener("visibilitychange", pruefen);
})();


// --- 3) Ladeanzeige ------------------------------------------------------------------
// <form data-lade-text="Kostenvoranschlag wird erstellt …"> : Knopf sperren und Text zeigen
for (const formular of document.querySelectorAll("form[data-lade-text]")) {
  formular.addEventListener("submit", (ereignis) => {
    if (ereignis.defaultPrevented) return;  // z. B. Rueckfrage mit "Abbrechen" beantwortet
    const knopf = formular.querySelector("button[type=submit], button:not([type])");
    if (!knopf) return;
    // erst im naechsten Moment sperren, sonst schickt der Browser das Formular nicht ab
    setTimeout(() => {
      knopf.disabled = true;
      knopf.innerHTML = '<span class="lade" aria-hidden="true"></span>' + formular.dataset.ladeText;
      const info = formular.querySelector(".lade-info");
      if (info) info.hidden = false;
    }, 0);
  });
}
