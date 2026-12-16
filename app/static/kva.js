// Kleines JavaScript fuer die KVA-Seite.
//
// Bild dazu: Der Taschenrechner neben der Tabelle.
// 1) Beim Tippen rechnet er die Summen SOFORT neu (nur im Browser).
// 2) Verlaesst man ein Feld, speichert er die Aenderung beim Server
//    (an den Schaltern aus Baustein 2: /kva/.../positionen/...).
//    Der Server rechnet nochmal nach, seine Zahlen gelten am Ende.

const tabelle = document.getElementById("kva-tabelle");
const kvaId = tabelle.dataset.kvaId;
const mwstProzent = Number(tabelle.dataset.mwst);
const stundensatzCent = Number(tabelle.dataset.stundensatz);
const awPreisCent = Number(tabelle.dataset.awPreis);  // 0 = Werkstatt rechnet nicht in AW
const arbeitseinheit = tabelle.dataset.arbeitseinheit; // "Std" oder "AW" (Einstellungen)
const awProStunde = Number(tabelle.dataset.awProStunde) || 12;  // z. B. 12 AW = 1 Stunde
// Stand des KVA, den dieser Bildschirm kennt (siehe stand_hochzaehlen in routen_kva.py)
let stand = Number(tabelle.dataset.stand);

// Merkt sich laufende Speichervorgaenge, damit "An Kunden senden" darauf warten kann
let offeneSpeicherungen = [];


// --- Umrechnen: Euro-Text <-> Cent -----------------------------------------

// "55,50" -> 5550
function euroZuCent(text) {
  const zahl = parseFloat(text.replace(",", "."));
  return isNaN(zahl) ? 0 : Math.round(zahl * 100);
}

// 5550 -> "55,50 €"
function centZuEuro(cent) {
  return (cent / 100).toFixed(2).replace(".", ",") + " €";
}


// --- 1) Sofort neu rechnen (nur im Browser) ---------------------------------

function summenNeuRechnen() {
  let netto = 0;
  for (const zeile of tabelle.querySelectorAll("tbody tr")) {
    const menge = parseFloat(zeile.querySelector("[name=menge]").value) || 0;
    const preis = euroZuCent(zeile.querySelector("[name=einzelpreis]").value);
    const summe = Math.round(menge * preis);
    zeile.querySelector(".zeilensumme").textContent = centZuEuro(summe);
    netto += summe;
  }
  const mwst = Math.round(netto * mwstProzent / 100);
  zeigeSummen({netto_cent: netto, mwst_cent: mwst, brutto_cent: netto + mwst});
}

function zeigeSummen(kva) {
  document.getElementById("netto").textContent = centZuEuro(kva.netto_cent);
  document.getElementById("mwst").textContent = centZuEuro(kva.mwst_cent);
  document.getElementById("brutto").textContent = centZuEuro(kva.brutto_cent);
}


// --- Speicher-Anzeige oben: "✓ Alles gespeichert · 11:31" / "Speichert …" / rot ----

const leiste = document.getElementById("speicher-leiste");
const leisteText = document.getElementById("speicher-text");
let laufend = 0;          // wie viele Speicherungen gerade unterwegs sind
let fehlgeschlagen = false;
let getippt = false;      // im Feld getippt, aber noch nicht abgeschickt

function uhrzeit() {
  return new Date().toLocaleTimeString("de-DE", {hour: "2-digit", minute: "2-digit"});
}

function speicherAnzeige(zustand, text) {
  leiste.className = "speicher-leiste " + zustand;
  leisteText.textContent = text;
  document.getElementById("speicher-neu-laden").hidden = zustand !== "fehler";
}

function anzeigeAktualisieren() {
  if (fehlgeschlagen) return;  // rot bleibt stehen, bis neu geladen wird
  if (laufend > 0 || getippt) speicherAnzeige("speichert", "Speichert …");
  else speicherAnzeige("gespeichert", "✓ Alles gespeichert · " + uhrzeit());
}

function speichernFehlgeschlagen(text) {
  fehlgeschlagen = true;
  speicherAnzeige("fehler", text || "Nicht gespeichert – bitte Seite neu laden");
}

// Die Leiste klebt direkt unter der Kopfzeile (die ist je nach Bildschirm unterschiedlich hoch)
function leisteAnpassen() {
  const kopf = document.querySelector("header");
  leiste.style.top = (kopf ? kopf.offsetHeight : 0) + "px";
}
leisteAnpassen();
window.addEventListener("resize", leisteAnpassen);
anzeigeAktualisieren();

// Wer die Seite verlaesst, waehrend noch gespeichert wird (oder es nicht geklappt hat),
// bekommt vom Browser die Frage "Seite wirklich verlassen?"
window.addEventListener("beforeunload", (ereignis) => {
  if (window.sendenFertig) return;  // gerade an den Kunden gesendet -> Seite laedt neu
  if (laufend > 0 || getippt || fehlgeschlagen) {
    ereignis.preventDefault();
    ereignis.returnValue = "";
  }
});


// --- 2) Beim Server speichern -------------------------------------------------

// Zeigt die rote Leiste "Jemand anders hat geaendert - Seite neu laden"
function zeigeVeraltet(text) {
  document.getElementById("veraltet-text").textContent = text;
  document.getElementById("veraltet").querySelector("button").hidden = false;
  document.getElementById("veraltet").hidden = false;
  document.getElementById("veraltet").scrollIntoView({behavior: "smooth"});
}

// Speichervorgaenge laufen NACHEINANDER (wie eine Warteschlange an der Kasse),
// damit jeder den richtigen Stand mitschickt.
let warteschlange = Promise.resolve();

function anServer(methode, adresse, daten) {
  const naechster = warteschlange.then(() => wirklichSenden(methode, adresse, daten));
  warteschlange = naechster.catch(() => {});  // ein Fehler soll die Schlange nicht blockieren
  return naechster;
}

// Schickt eine Anfrage an einen Schalter und zeigt danach die Summen vom Server.
async function wirklichSenden(methode, adresse, daten) {
  laufend++;
  anzeigeAktualisieren();
  try {
    adresse += (adresse.includes("?") ? "&" : "?") + "stand=" + stand;
    let antwort;
    try {
      antwort = await fetch(adresse, {
        method: methode,
        headers: {"Content-Type": "application/json"},
        body: daten ? JSON.stringify(daten) : undefined,
      });
    } catch {
      // Kein Netz / Server aus
      speichernFehlgeschlagen("Nicht gespeichert – keine Verbindung. Bitte Seite neu laden.");
      throw new Error("Keine Verbindung");
    }
    if (antwort.status === 409) {
      // Jemand anders war schneller: NICHT ueberschreiben, sondern Bescheid sagen
      const fehler = await antwort.json();
      speichernFehlgeschlagen();
      zeigeVeraltet(fehler.detail);
      throw new Error("Veraltet");
    }
    if (!antwort.ok) {
      speichernFehlgeschlagen();
      throw new Error("Speichern fehlgeschlagen");
    }
    const kva = await antwort.json();
    stand = kva.stand;
    document.getElementById("stand-feld").value = stand;
    zeigeSummen(kva);
    return kva;
  } finally {
    laufend--;
    anzeigeAktualisieren();
  }
}

// Ein Feld wurde geaendert -> nur dieses Feld an den Server schicken
// (nur wenn sich wirklich etwas geaendert hat: data-gesendet merkt sich den letzten Wert)
function feldSpeichern(eingabe) {
  if (!eingabe.name) return;
  const zuletzt = eingabe.dataset.gesendet ?? eingabe.defaultValue;
  if (eingabe.tagName !== "SELECT" && eingabe.value === zuletzt) return;
  eingabe.dataset.gesendet = eingabe.value;
  const zeile = eingabe.closest("tr");
  const adresse = `/kva/${kvaId}/positionen/${zeile.dataset.positionId}`;
  let daten = {};
  if (eingabe.name === "bezeichnung") daten.bezeichnung = eingabe.value;
  if (eingabe.name === "menge") daten.menge = parseFloat(eingabe.value) || 0;
  if (eingabe.name === "artikelnummer") daten.artikelnummer = eingabe.value.trim() || null;
  if (eingabe.name === "einzelpreis") {
    daten.einzelpreis_cent = euroZuCent(eingabe.value);
    // Preis eingetragen -> gelbe Markierung "Preis fehlt" weg
    if (daten.einzelpreis_cent > 0) {
      zeile.classList.remove("preis-fehlt");
      const hinweis = zeile.querySelector(".fehlt-text");
      if (hinweis) hinweis.remove();
      // Keine Zeile ohne Preis mehr: die gelben/roten Hinweise oben ausblenden
      if (!tabelle.querySelector("tr.preis-fehlt")) {
        const oben = document.getElementById("hinweis-preis-fehlt");
        if (oben) oben.hidden = true;
        if (document.getElementById("veraltet-text").textContent.includes("Preis")) {
          document.getElementById("veraltet").hidden = true;
        }
      }
    }
  }
  if (eingabe.name === "einheit") {
    // Arbeitszeit von Stunden auf AW umstellen (oder zurueck): Preis passend mitsetzen
    // Menge mit umrechnen: 1,5 Std = 18 AW (bei 12 AW pro Stunde) und zurueck
    const mengeFeld = zeile.querySelector("[name=menge]");
    const menge = parseFloat(mengeFeld.value) || 0;
    const neueMenge = eingabe.value === "AW" ? Math.round(menge * awProStunde)
                                             : Math.round(menge / awProStunde * 100) / 100;
    mengeFeld.value = neueMenge;
    daten.menge = neueMenge;
    daten.einheit = eingabe.value;
    daten.einzelpreis_cent = eingabe.value === "AW" ? awPreisCent : stundensatzCent;
    zeile.querySelector("[name=einzelpreis]").value = (daten.einzelpreis_cent / 100).toFixed(2).replace(".", ",");
    summenNeuRechnen();
  }

  const speicherung = anServer("PATCH", adresse, daten);
  offeneSpeicherungen.push(speicherung);
}


// --- Wer reagiert auf was? ----------------------------------------------------

// "input" = bei jedem Tastendruck, "change" = wenn man das Feld verlaesst.
// Gespeichert wird beim Verlassen des Feldes - oder spaetestens 1,5 Sekunden nach dem letzten Tippen.
const tippWecker = new Map();
tabelle.addEventListener("input", (ereignis) => {
  summenNeuRechnen();
  const feld = ereignis.target;
  if (feld.tagName === "SELECT") return;
  getippt = true;
  anzeigeAktualisieren();
  clearTimeout(tippWecker.get(feld));
  tippWecker.set(feld, setTimeout(() => {
    tippWecker.delete(feld);
    getippt = tippWecker.size > 0;
    feldSpeichern(feld);
    anzeigeAktualisieren();
  }, 1500));
});
tabelle.addEventListener("change", (ereignis) => {
  const feld = ereignis.target;
  clearTimeout(tippWecker.get(feld));
  tippWecker.delete(feld);
  getippt = tippWecker.size > 0;
  feldSpeichern(feld);
  anzeigeAktualisieren();
});

// Reinklicken in ein Feld markiert den Inhalt: Tippen ersetzt ihn (keine "0,00" mehr davor)
let geradeMarkiert = null;
tabelle.addEventListener("focusin", (ereignis) => {
  const feld = ereignis.target;
  if (feld.tagName === "INPUT" && !feld.disabled) {
    feld.select();
    geradeMarkiert = feld;
  }
});
// Das Loslassen der Maus wuerde die Markierung sonst gleich wieder aufheben
tabelle.addEventListener("mouseup", (ereignis) => {
  if (ereignis.target === geradeMarkiert) ereignis.preventDefault();
  geradeMarkiert = null;
});

// Alles, was gerade getippt wird, sofort speichern und warten, bis der Server fertig ist
window.allesGespeichert = async () => {
  for (const [feld, wecker] of tippWecker) {
    clearTimeout(wecker);
    feldSpeichern(feld);
  }
  tippWecker.clear();
  getippt = false;
  anzeigeAktualisieren();
  await Promise.all(offeneSpeicherungen);
  await warteschlange;
  if (fehlgeschlagen) throw new Error("Nicht gespeichert");
};

// Muelleimer-Knopf: Zeile loeschen
tabelle.addEventListener("click", async (ereignis) => {
  if (!ereignis.target.classList.contains("loeschen")) return;
  const zeile = ereignis.target.closest("tr");
  if (!confirm("Diese Zeile wirklich löschen?")) return;
  await anServer("DELETE", `/kva/${kvaId}/positionen/${zeile.dataset.positionId}`);
  zeile.remove();
});

// Neue Zeilen: beim Server anlegen, Seite neu laden und gleich in die neue Zeile springen
function nachNeuerZeile() {
  sessionStorage.setItem("kva-neue-zeile", kvaId);
  window.sendenFertig = true;  // gespeichert ist ja schon: keine Rueckfrage beim Neuladen
  location.reload();
}
document.getElementById("neu-teil").addEventListener("click", async () => {
  await anServer("POST", `/kva/${kvaId}/positionen`,
                 {art: "teil", bezeichnung: "", menge: 1, einzelpreis_cent: 0});
  nachNeuerZeile();
});
document.getElementById("neu-arbeit").addEventListener("click", async () => {
  const inAW = arbeitseinheit === "AW" && awPreisCent > 0;
  await anServer("POST", `/kva/${kvaId}/positionen`,
                 {art: "arbeit", bezeichnung: "", menge: 1, einheit: inAW ? "AW" : "Std",
                  einzelpreis_cent: inAW ? awPreisCent : stundensatzCent});
  nachNeuerZeile();
});
if (sessionStorage.getItem("kva-neue-zeile") === kvaId) {
  sessionStorage.removeItem("kva-neue-zeile");
  const zeilen = tabelle.querySelectorAll("tbody tr");
  const feld = zeilen.length ? zeilen[zeilen.length - 1].querySelector("[name=bezeichnung]") : null;
  if (feld) { feld.scrollIntoView({block: "center"}); feld.focus(); }
}

// Kurze Erfolgsmeldung nach dem Neuladen (z. B. "2 Preise zugeordnet")
const merkMeldung = sessionStorage.getItem("kva-meldung-" + kvaId);
if (merkMeldung) {
  sessionStorage.removeItem("kva-meldung-" + kvaId);
  const kasten = document.createElement("div");
  kasten.className = "hinweis ok";
  kasten.textContent = merkMeldung;
  tabelle.before(kasten);
}


// --- Aus der Preisliste waehlen ---------------------------------------------------

const preisDialog = document.getElementById("preisliste-dialog");
const sucheFeld = document.getElementById("preisliste-suche");
const trefferListe = document.getElementById("preisliste-treffer");
let auswahlZeile = null;   // null = neue Zeile anlegen, sonst diese Zeile ersetzen
let sucheWecker = null;

async function preislisteSuchen() {
  const antwort = await fetch("/preisliste/suche?q=" + encodeURIComponent(sucheFeld.value));
  if (!antwort.ok) return;
  const {treffer} = await antwort.json();
  trefferListe.replaceChildren();
  for (const t of treffer) {
    const knopf = document.createElement("button");
    knopf.type = "button";
    knopf.className = "treffer";
    const name = document.createElement("span");
    name.textContent = t.bezeichnung + (t.artikelnummer ? ` · ${t.artikelnummer}` : "");
    const preis = document.createElement("b");
    preis.textContent = centZuEuro(t.preis_cent) + " / " + t.einheit;
    knopf.append(name, preis);
    knopf.addEventListener("click", () => preisWaehlen(t));
    const li = document.createElement("li");
    li.append(knopf);
    trefferListe.append(li);
  }
  document.getElementById("preisliste-leer").hidden = treffer.length > 0;
}

async function preisWaehlen(treffer) {
  preisDialog.close();
  try {
    if (auswahlZeile) {
      await anServer("PATCH", `/kva/${kvaId}/positionen/${auswahlZeile.dataset.positionId}`,
                     {preisposition_id: treffer.id});
    } else {
      await anServer("POST", `/kva/${kvaId}/positionen`, {preisposition_id: treffer.id, menge: 1});
    }
  } catch {
    return;  // Meldung steht schon oben
  }
  window.sendenFertig = true;
  location.reload();
}

function preislisteOeffnen(zeile) {
  auswahlZeile = zeile;
  const bezeichnung = zeile ? zeile.querySelector("[name=bezeichnung]").value : "";
  document.getElementById("preisliste-titel").textContent =
    zeile ? `Preis für „${bezeichnung}“ aus der Preisliste` : "Zeile aus der Preisliste hinzufügen";
  // Mit dem ersten Wort der Zeile vorsuchen (z. B. "Rücklicht")
  sucheFeld.value = bezeichnung.split(/\s+/)[0] || "";
  preisDialog.showModal();
  preislisteSuchen();
  sucheFeld.focus();
  sucheFeld.select();
}
sucheFeld.addEventListener("input", () => {
  clearTimeout(sucheWecker);
  sucheWecker = setTimeout(preislisteSuchen, 200);
});
document.getElementById("neu-aus-preisliste").addEventListener("click", () => preislisteOeffnen(null));
tabelle.addEventListener("click", (ereignis) => {
  if (ereignis.target.classList.contains("aus-preisliste")) {
    preislisteOeffnen(ereignis.target.closest("tr"));
  }
});

// "Preise neu zuordnen": Preisliste wurde ergaenzt -> fehlende Preise automatisch suchen
const zuordnenKnopf = document.getElementById("preise-zuordnen");
if (zuordnenKnopf) {
  zuordnenKnopf.addEventListener("click", async () => {
    zuordnenKnopf.disabled = true;
    let ergebnis;
    try {
      ergebnis = await anServer("POST", `/kva/${kvaId}/preise-zuordnen`);
    } catch {
      zuordnenKnopf.disabled = false;
      return;
    }
    if (ergebnis.zugeordnet > 0) {
      let text = `✓ ${ergebnis.zugeordnet} Preis${ergebnis.zugeordnet > 1 ? "e" : ""} aus der Preisliste eingetragen.`;
      if (ergebnis.noch_offen) text += ` Bei ${ergebnis.noch_offen} Zeile${ergebnis.noch_offen > 1 ? "n" : ""} fehlt er noch.`;
      sessionStorage.setItem("kva-meldung-" + kvaId, text);
      window.sendenFertig = true;
      location.reload();
    } else {
      zuordnenKnopf.disabled = false;
      document.getElementById("zuordnen-ergebnis").textContent =
        "Nichts Passendes in der Preisliste gefunden. Bitte bei der Zeile „📋 Aus Preisliste“ wählen oder den Preis eintippen.";
    }
  });
}


// --- An Kunden senden ---------------------------------------------------------

function sendenStopp(text, feld) {
  zeigeVeraltet(text);
  document.getElementById("veraltet").querySelector("button").hidden = true;
  if (feld) setTimeout(() => feld.focus(), 400);
}

// Erst pruefen, dann die Auswahl "WhatsApp / QR-Code / Link / E-Mail" zeigen (senden.js)
document.getElementById("freigeben-formular").addEventListener("submit", async (ereignis) => {
  ereignis.preventDefault();  // noch nicht abschicken
  // Erst frisch nachfragen, ob jemand anders den KVA gerade offen hat
  const info = await anwesenheitMelden();
  if (info && info.status !== "entwurf") return;  // wurde schon gesendet -> Meldung steht oben
  if (info && info.andere.length > 0) {
    const namen = info.andere.join(", ");
    if (!confirm(`${namen} hat diesen KVA gerade offen. Trotzdem an den Kunden senden?`)) return;
  }
  const zeilen = [...tabelle.querySelectorAll("tbody tr")];
  if (zeilen.length === 0) {
    sendenStopp("Der Kostenvoranschlag hat noch keine Zeilen.");
    return;
  }
  const ohneName = zeilen.find((z) => !z.querySelector("[name=bezeichnung]").value.trim());
  if (ohneName) {
    sendenStopp("Bei einer Zeile fehlt noch die Bezeichnung. Bitte eintragen oder die Zeile löschen.",
                ohneName.querySelector("[name=bezeichnung]"));
    return;
  }
  if (tabelle.querySelector("tr.preis-fehlt")) {
    sendenStopp("Bei einer Zeile fehlt noch der Preis (gelb markiert). Bitte erst den Preis eintragen.");
    return;
  }
  const nullPreis = zeilen.filter((z) => euroZuCent(z.querySelector("[name=einzelpreis]").value) === 0)
                          .map((z) => z.querySelector("[name=bezeichnung]").value.trim());
  if (nullPreis.length && !confirm(`Bei ${nullPreis.join(", ")} steht kein Preis (0,00 €).\n` +
                                   "Soll das so an den Kunden gehen (z. B. kostenlos)?")) return;
  try {
    await window.allesGespeichert();
  } catch {
    return;  // etwas wurde nicht gespeichert -> nicht senden
  }
  if (window.sendenDialogOeffnen) window.sendenDialogOeffnen();
  else ereignis.target.submit();   // Ersatz ohne Auswahl
});


// --- Wer hat den KVA sonst noch offen? -------------------------------------------

async function anwesenheitMelden() {
  const antwort = await fetch(`/kva/${kvaId}/anwesend`, {method: "POST"});
  if (!antwort.ok) return;
  const info = await antwort.json();
  if (info.status !== "entwurf") {
    // Jemand anders hat den KVA inzwischen an den Kunden gesendet -> alles sperren
    allesSperren(`${info.geaendert_von || "Jemand"} hat diesen KVA an den Kunden gesendet. ` +
                 "Bearbeiten ist nicht mehr möglich.");
    return info;
  }
  const kasten = document.getElementById("andere-bearbeiter");
  document.getElementById("andere-namen").textContent = info.andere.join(", ");
  kasten.hidden = info.andere.length === 0;
  // Hat jemand anders inzwischen etwas geaendert, das dieser Bildschirm nicht kennt?
  if (info.stand !== stand) {
    await warteschlange;  // vielleicht ist es nur die eigene, noch laufende Speicherung
    if (info.stand > stand) {
      zeigeVeraltet(`${info.geaendert_von || "Jemand"} hat diesen KVA gerade geändert.`);
    }
  }
  return info;
}
const wecker = setInterval(anwesenheitMelden, 15000);  // alle 15 Sekunden

// Felder und Knoepfe sperren und erklaeren, warum
function allesSperren(text) {
  clearInterval(wecker);
  for (const feld of document.querySelectorAll("#kva-tabelle input, #kva-tabelle button, " +
                                                 "#neu-teil, #neu-arbeit, #freigeben-formular button")) {
    feld.disabled = true;
  }
  document.getElementById("andere-bearbeiter").hidden = true;
  zeigeVeraltet(text);
}

// Seite wird geschlossen: Bescheid sagen (sendBeacon klappt auch beim Schliessen)
window.addEventListener("pagehide", () => navigator.sendBeacon(`/kva/${kvaId}/verlassen`));
