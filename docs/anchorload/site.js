const galleries = {
  pakete: {
    de: ["Klappe ein DLC-Paket auf, um Status und Fortschritt pro Datei zu sehen. Wähle eine Zeile aus, um die Details zu öffnen.", "AnchorLoad-Warteschlange mit aufgeklapptem DLC-Paket und Status pro Datei."],
    en: ["Expand a DLC package to see each file’s status and progress. Select a row to show its details.", "AnchorLoad queue with an expanded DLC package and per-file status."]
  },
  eingang: {
    de: ["Füge Dateilinks ein oder öffne eine DLC-Datei. Im Eingang wählst du den Downloadweg und verwaltest deine Hoster-Konten.", "Link-Eingang mit DLC-Import und Auswahl des Downloadwegs"],
    en: ["Paste file links or open a DLC file. Choose a download method and manage your hosting accounts in the inbox.", "Inbox with DLC import and hosting account options"]
  },
  downloads: {
    de: ["DLC-Pakete und einzelne Downloads stehen in derselben Liste. Suche und Filter helfen dir, einen Transfer wiederzufinden.", "Warteschlange mit geschlossenen Paketen und einzelnen Dateien."],
    en: ["DLC packages and individual downloads share one list. Search and filters help you find a transfer.", "Queue with collapsed packages and individual files."]
  },
  aufnahme: {
    de: ["Spiele Musik in der Spotify-App auf deinem Windows-Gerät ab. Mit der integrierten Spytify-Aufnahme kannst du die lokale Wiedergabe als Audiodatei speichern.", "AnchorLoad mit integrierter Musikaufnahme"],
    en: ["Play music in the Spotify app on your Windows device. The integrated Spytify recorder can save that local playback as an audio file.", "AnchorLoad with its integrated music recorder"]
  }
};

const tabs = Array.from(document.querySelectorAll("[data-tab]"));
const language = document.documentElement.lang;
const imageDirectory = language === "en" ? "../anchorload/" : "./anchorload/";
const queueImages = {pakete: "queue-open", downloads: "queue-closed"};
if (language === "de" && new URLSearchParams(location.search).get("lang") === "en") {
  location.replace("./en/" + location.hash);
}
function showGallery(name) {
  const [description, alt] = galleries[name][language];
  document.getElementById("gallery-description").textContent = description;
  const image = document.getElementById("preview-image");
  const queueImage = queueImages[name];
  image.width = queueImage ? 1320 : 1170;
  image.height = queueImage ? 770 : 730;
  image.src = imageDirectory + (queueImage ? queueImage + "-" + language + ".webp" : name + ".png");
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
showGallery("pakete");
