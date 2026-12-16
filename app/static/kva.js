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
const statusZeile = document.getElementById("speicher-status");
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
  statusZeile.textContent = "Speichere …";
  adresse += (adresse.includes("?") ? "&" : "?") + "stand=" + stand;
  const antwort = await fetch(adresse, {
    method: methode,
    headers: {"Content-Type": "application/json"},
    body: daten ? JSON.stringify(daten) : undefined,
  });
  if (antwort.status === 409) {
    // Jemand anders war schneller: NICHT ueberschreiben, sondern Bescheid sagen
    const fehler = await antwort.json();
    statusZeile.textContent = "❌ Nicht gespeichert";
    zeigeVeraltet(fehler.detail);
    throw new Error("Veraltet");
  }
  if (!antwort.ok) {
    statusZeile.textContent = "❌ Konnte nicht gespeichert werden. Bitte nochmal versuchen.";
    throw new Error("Speichern fehlgeschlagen");
  }
  const kva = await antwort.json();
  stand = kva.stand;
  document.getElementById("stand-feld").value = stand;
  zeigeSummen(kva);
  statusZeile.textContent = "✓ Gespeichert";
  return kva;
}

// Ein Feld wurde geaendert -> nur dieses Feld an den Server schicken
function feldSpeichern(eingabe) {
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

// "input" = bei jedem Tastendruck, "change" = wenn man das Feld verlaesst
tabelle.addEventListener("input", summenNeuRechnen);
tabelle.addEventListener("change", (ereignis) => feldSpeichern(ereignis.target));

// Muelleimer-Knopf: Zeile loeschen
tabelle.addEventListener("click", async (ereignis) => {
  if (!ereignis.target.classList.contains("loeschen")) return;
  const zeile = ereignis.target.closest("tr");
  if (!confirm("Diese Zeile wirklich löschen?")) return;
  await anServer("DELETE", `/kva/${kvaId}/positionen/${zeile.dataset.positionId}`);
  zeile.remove();
});

// Neue Zeilen: beim Server anlegen, dann Seite neu laden
document.getElementById("neu-teil").addEventListener("click", async () => {
  await anServer("POST", `/kva/${kvaId}/positionen`,
                 {art: "teil", bezeichnung: "Neues Teil", menge: 1, einzelpreis_cent: 0});
  location.reload();
});
document.getElementById("neu-arbeit").addEventListener("click", async () => {
  const inAW = arbeitseinheit === "AW" && awPreisCent > 0;
  await anServer("POST", `/kva/${kvaId}/positionen`,
                 {art: "arbeit", bezeichnung: "Arbeitszeit", menge: 1, einheit: inAW ? "AW" : "Std",
                  einzelpreis_cent: inAW ? awPreisCent : stundensatzCent});
  location.reload();
});

// An Kunden senden: erst warten, bis alles gespeichert ist, dann wirklich abschicken
document.getElementById("freigeben-formular").addEventListener("submit", async (ereignis) => {
  ereignis.preventDefault();  // noch nicht abschicken
  // Erst frisch nachfragen, ob jemand anders den KVA gerade offen hat
  const info = await anwesenheitMelden();
  if (info && info.status !== "entwurf") return;  // wurde schon gesendet -> Meldung steht oben
  if (info && info.andere.length > 0) {
    const namen = info.andere.join(", ");
    if (!confirm(`${namen} hat diesen KVA gerade offen. Trotzdem an den Kunden senden?`)) return;
  }
  if (tabelle.querySelector("tr.preis-fehlt")) {
    zeigeVeraltet("Bei einer Zeile fehlt noch der Preis (gelb markiert). Bitte erst den Preis eintragen.");
    document.getElementById("veraltet").querySelector("button").hidden = true;
    return;
  }
  if (!confirm("KVA an den Kunden senden? Danach ist er gesperrt, bis der Kunde antwortet.")) return;
  try {
    await Promise.all(offeneSpeicherungen);
  } catch {
    return;  // etwas wurde nicht gespeichert -> nicht senden
  }
  ereignis.target.submit();   // jetzt abschicken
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
