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

const tabs = Array.from(document.querySelectorAll("[data-tab]"));
const language = document.documentElement.lang;
const imageDirectory = language === "en" ? "../anchorload/" : "./anchorload/";
if (language === "de" && new URLSearchParams(location.search).get("lang") === "en") {
  location.replace("./en/" + location.hash);
}
function showGallery(name) {
  const [description, alt] = galleries[name][language];
  document.getElementById("gallery-description").textContent = description;
  const image = document.getElementById("preview-image");
  image.src = imageDirectory + name + ".png";
  image.alt = alt;
  document.getElementById("open-preview").href = image.src;
  document.getElementById("app-preview").setAttribute("aria-labelledby","tab-" + name);
  for (const tab of tabs) {
    const active = tab.dataset.tab === name;
    tab.setAttribute("aria-selected", String(active));
    tab.tabIndex = active ? 0 : -1;
  }
}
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
showGallery("eingang");
