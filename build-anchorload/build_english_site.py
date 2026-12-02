"""Generate the crawlable English page from the German page's translation attributes."""
from html import escape, unescape
from pathlib import Path
import re

docs = Path(__file__).resolve().parents[1] / "docs"
page = (docs / "index.html").read_text(encoding="utf-8")
element = re.compile(r'<(?P<tag>[a-z][\w-]*)(?P<attrs>[^<>]*?) data-en="(?P<value>[^"]*)"(?P<after>[^<>]*)>[^<]*</(?P=tag)>')
page = element.sub(lambda m: f'<{m["tag"]}{m["attrs"]}{m["after"]}>{escape(unescape(m["value"]))}</{m["tag"]}>', page)

for current, translation in (("aria-label", "data-en-label"), ("alt", "data-en-alt")):
    pattern = rf'(<[^<>]*?)\b({current})="[^"]*"([^<>]*?)\s+{translation}="([^"]*)"([^<>]*)>'
    page = re.sub(pattern, lambda m: f'<{m[1][1:]}{m[2]}="{m[4]}"{m[3]}{m[5]}>', page)
assert "data-en=" not in page
page = page.replace('<html lang="de">', '<html lang="en">')
page = page.replace('Downloadmanager für Windows', 'Download manager for Windows')
page = page.replace('AnchorLoad bündelt DLC-Container, Direktlinks und Hoster-Downloads in einer portablen Windows-App.',
                    'AnchorLoad organizes DLC packages, direct links and hosting transfers in a portable Windows app.')
page = page.replace('DLC-Container, Direktlinks und Hoster-Downloads in einer portablen Windows-App.',
                    'DLC packages, direct links and hosting transfers in a portable Windows app.')
page = page.replace('/AnchorLoad/">', '/AnchorLoad/en/">', 2)
page = page.replace('href="./anchorload/', 'href="../anchorload/').replace('src="./anchorload/', 'src="../anchorload/')
page = page.replace('<a href="./" lang="de" hreflang="de" aria-current="page"', '<a href="../" lang="de" hreflang="de"')
page = page.replace('<a href="./en/" lang="en" hreflang="en"', '<a href="./" lang="en" hreflang="en" aria-current="page"')
page = page.replace("Füge Dateilinks ein oder öffne eine DLC-Datei. Im Eingang wählst du den Downloadweg und verwaltest deine Hoster-Konten.",
                    "Paste file links or open a DLC file. Choose a download method and manage your hosting accounts in the inbox.")
page = page.replace('alt="Link-Eingang mit DLC-Import und Auswahl des Downloadwegs"', 'alt="Inbox with DLC import and hosting account options"')
(docs / "en").mkdir(exist_ok=True)
(docs / "en" / "index.html").write_text(page, encoding="utf-8", newline="\n")
