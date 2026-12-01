const galleries = {
  pakete: {
    de: ["Klappe Container und Unterpakete auf. Auch wenn eine Datei zu mehreren Paketen gehört, behält jeder Eintrag seinen Fortschritt.", "Pakete mit aufgeklapptem DLC-Container und einzelnen Dateien"],
    en: ["Expand containers and nested packages. When one file belongs to several packages, each entry keeps its progress.", "Packages with an expanded DLC container and its individual files"]
  },
  eingang: {
    de: ["Füge Dateilinks ein oder öffne eine DLC-Datei. Im Eingang wählst du den Downloadweg und verwaltest deine Hoster-Konten.", "Link-Eingang mit DLC-Import und Auswahl des Downloadwegs"],
    en: ["Paste file links or open a DLC file. Choose a download method and manage your hosting accounts in the inbox.", "Inbox with DLC import and hosting account options"]
  },
  downloads: {
    de: ["In der Downloadansicht siehst du laufende und abgeschlossene Aufgaben. Suchtext und Filter grenzen die Liste ein.", "Downloadansicht mit lokal übertragenen Beispieldateien"],
    en: ["See active and completed tasks in the downloads view. Search and filters help you narrow the list.", "Downloads view with locally transferred sample files"]
  },
  aufnahme: {
    de: ["Spiele Musik in der Spotify-App auf deinem Windows-Gerät ab. Mit der integrierten Spytify-Aufnahme kannst du die lokale Wiedergabe als Audiodatei speichern.", "AnchorLoad mit integrierter Musikaufnahme"],
    en: ["Play music in the Spotify app on your Windows device. The integrated Spytify recorder can save that local playback as an audio file.", "AnchorLoad with its integrated music recorder"]
  }
};

const translations = Array.from(document.querySelectorAll("[data-en]"), node => ({node, de: node.textContent, en: node.dataset.en}));
const labels = Array.from(document.querySelectorAll("[data-en-label]"), node => ({node, de: node.getAttribute("aria-label"), en: node.dataset.enLabel}));
const alternatives = Array.from(document.querySelectorAll("[data-en-alt]"), node => ({node, de: node.alt, en: node.dataset.enAlt}));
const tabs = Array.from(document.querySelectorAll("[data-tab]"));
let language = new URLSearchParams(location.search).get("lang") === "en" ? "en" : "de";
let gallery = "eingang";
function showGallery(name) {
  gallery = name;
  const [description, alt] = galleries[name][language];
  document.getElementById("gallery-description").textContent = description;
  const image = document.getElementById("preview-image");
  image.src = "./anchorload/" + name + ".png";
  image.alt = alt;
  document.getElementById("open-preview").href = image.src;
  document.getElementById("app-preview").setAttribute("aria-labelledby","tab-" + name);
  for (const tab of tabs) {
    const active = tab.dataset.tab === name;
    tab.setAttribute("aria-selected", String(active));
    tab.tabIndex = active ? 0 : -1;
  }
}
function setLanguage(value, updateLocation) {
  language = value;
  document.documentElement.lang = value;
  document.title = value === "en" ? "AnchorLoad · Download manager for Windows" : "AnchorLoad · Downloadmanager für Windows";
  for (const item of translations) item.node.textContent = item[value];
  for (const item of labels) item.node.setAttribute("aria-label",item[value]);
  for (const item of alternatives) item.node.alt = item[value];
  for (const button of document.querySelectorAll("[data-lang]")) {
    button.setAttribute("aria-pressed", String(button.dataset.lang === value));
  }
  if (updateLocation) {
    const url = new URL(location.href);
    if (value === "en") url.searchParams.set("lang",value);
    else url.searchParams.delete("lang");
    history.replaceState(null,"",url);
  }
  showGallery(gallery);
}
for (const button of document.querySelectorAll("[data-lang]")) button.addEventListener("click",() => setLanguage(button.dataset.lang,true));
document.querySelector(".hero-product a").addEventListener("click",() => showGallery("pakete"));
for (const tab of tabs) {
  tab.addEventListener("click",() => showGallery(tab.dataset.tab));
  tab.addEventListener("keydown",event => {
    const index = tabs.indexOf(tab);
    const destinations = {ArrowLeft:(index+tabs.length-1)%tabs.length,ArrowRight:(index+1)%tabs.length,Home:0,End:tabs.length-1};
    if (!Object.hasOwn(destinations,event.key)) return;
    event.preventDefault();
    const next = tabs[destinations[event.key]];
    next.focus();
    showGallery(next.dataset.tab);
  });
}
setLanguage(language,false);
