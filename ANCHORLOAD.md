# AnchorLoad für Windows x64

AnchorLoad ist ein Fork von Ghost Downloader. Die Windows-App importiert DLC-Container mit dem pyLoad-Decoder in einem lokalen Hilfsprozess. Für DDownload und LinkSnappy stehen eigene Kontoanbindungen zur Verfügung. Weitere Hoster und Multihoster nutzen die JDownloader-2-Komponente mit ihrem originalen Kontomanager. Deren Plugin- und Kontounterstützung richtet sich nach dem jeweils installierten JDownloader-Stand.

## Große Downloads zusammenhalten

Die **Warteschlange** zeigt Einzeldateien und Pakete gemeinsam. Klappe ein Paket auf, um Status, Fortschritt und Fehler je Link zu sehen. Über **Pakete** grenzt du die Ansicht auf Container ein. Die Details bieten Aktionen für die Auswahl. **Erweitert** öffnet die zusätzlichen Download-Werkzeuge wie Zeitplan und Abschlussaktionen.

Im **Eingang** öffnest du eine Datei über **DLC öffnen**. AnchorLoad führt den Container als einen Eintrag unter **Pakete** und übernimmt die Paketnamen aus der DLC-Datei. Einzelne HTTP- oder HTTPS-Dateilinks kannst du zeilenweise einfügen und über **Links gruppieren** einem eigenen Paketnamen zuordnen. Das eignet sich auch für mehrteilige Archive.

Der eingebaute DLC-Decoder sendet den Schlüsselblock per HTTPS an den JDownloader-Schlüsseldienst. Er öffnet alle DLC-Dateien selbst, auch bei ausgewählten Plug-ins im Eingang. JDownloader startet für Pakete erst, wenn du seine Plug-ins als Downloadweg wählst. Direkte Dateilinks sowie geeignete GoFile-, DDownload- und LinkSnappy-Links gelangen über AnchorLoads eigene Warteschlange zum Ziel. Liefert ein Dateiauftrag stattdessen eine Webseite, zeigt AnchorLoad die Ursache an.

GoFile-Freigaben kannst du sofort in die Warteschlange übernehmen. Die Paketansicht zeigt pro Link **Eingereiht · ungeprüft**, danach die Prüfung und den Downloadstatus. Zum Start hinterlegst du unter **Eingang → Konten → GoFile** deinen Premium-API-Token. Verwende bei Freigaben mit mehreren Dateien einen Link zur einzelnen Datei oder einen DLC-Eintrag mit eindeutig passendem Dateinamen. [GoFile-API](https://gofile.io/api#files-folders)

Die oberste Zeile zeigt die Zahl der fertigen Dateien und die bekannte Datenmenge. Mit den Pfeilen klappst du Pakete und Dateien einzeln auf. Wähle einen ganzen Container, ein Unterpaket oder einzelne Dateien und klicke **Downloads vorbereiten**. Danach wählst du den Downloadweg. Mit **Nur Fehler** und derselben Schaltfläche startest du gezielt fehlgeschlagene Dateien erneut. Pakete und der Stand nativer Downloads bleiben im lokalen Profil gespeichert. Bei Übergabe an die JDownloader-Komponente zeigt der Paketeintrag die Übergabe an. Plug-in-Aufträge erscheinen im Downloadbereich und im ursprünglichen Plug-in-Fenster.

## Click’n’Load aus dem Browser

Wähle im **Eingang** oben **Click’n’Load aktivieren**. Klicke dann im Browser auf den Click’n’Load-Button der Seite. Das übermittelte Paket öffnet sich in AnchorLoad zur Prüfung. Wähle dort den Downloadweg. Die Übergabe selbst startet keine Downloads.

Der Empfang läuft lokal auf Port 9666, solange das Fenster geöffnet und der Empfang aktiviert ist. Wenn JDownloader oder ein anderer Downloadmanager diesen Port bereits belegt, beende dessen Click’n’Load-Empfang zuerst. AnchorLoad versteht Klartextformulare und verschlüsselte Click’n’Load-2-Formulare mit dem üblichen festen AES-Schlüssel. Übergebene Archivpasswörter werden beim Import nicht übernommen.

## Archive nach dem Download entpacken

Klappe unter **Pakete** einen Container auf, wähle das gewünschte Unterpaket und öffne **Entpacken …**. AnchorLoad wartet, bis alle Dateien dieses Pakets lokal über die eigene Warteschlange abgeschlossen sind. ZIP-, RAR- und 7z-Archive werden in einen neuen Ordner entpackt. Fehlende Teile oder falsche Passwörter erscheinen im Paketstatus. Die Originalarchive bleiben erhalten.

Ein optionales Archivpasswort speichert AnchorLoad in der Windows-Anmeldeinformationsverwaltung. Korrigiere es über **Entpacken …**, um einen fehlgeschlagenen Vorgang erneut auszuführen. Bei an den JDownloader-Hoster-Manager übergebenen Paketen gelten dessen eigene Entpackoptionen.

## Musik und Video

Für HLS unter **Direktlink** die Playlist-URL (`.m3u8`) einfügen. Die Windows-Vollversion enthält N_m3u8DL-RE und FFmpeg für Videos und Livestreams. In der Kompaktversion findest du beide Komponenten in den Einstellungen.

Unter **Musikaufnahme** kannst du einen Spotify-Teillink öffnen, einen Aufnahmeordner wählen und den Ton der Spotify-Desktop-App in Echtzeit aufnehmen. Der Link wählt einen Titel, ein Album oder eine Playlist aus. Die Wiedergabe startest du in Spotify auf diesem PC. Die Aufnahmefunktion nutzt die mitgelieferten Spytify-Kommandozeilenprogramme und einen lokalen Steuersocket. Der Fehlerberichtsdienst des Rekorders ist für diese Integration ausgeschaltet. Die Aufnahme mit einem persönlichen Spotify-Konto gehört nicht zu den automatisierten Tests.

Für YouTube einen Videolink unter **Eingang** einfügen und **Direktdownload** auswählen. Die YouTube-Laufzeit und die vollständige FFmpeg-Version für Video lassen sich in den Einstellungen installieren. Der für Musik mitgelieferte Encoder ist auf Audio spezialisiert.

## Programm bauen

Vorausgesetzt werden Windows x64, PowerShell, Git, der Paketmanager uv und der C#-Compiler des .NET Framework 4.x unter Windows. Der Build lädt die durch die Lockdateien festgelegten Python-Versionen und Pakete. Aus dem entpackten Quellordner in PowerShell ausführen:

```powershell
& .\build-anchorload\build_windows.ps1
```

Die gebaute Anwendung liegt unter `.anchorload-build\AnchorLoad\AnchorLoad.exe`. Der gesamte Ordner bildet zusammen die portable Ausgabe. Oberfläche und DLC-Hilfsprozess verwenden dieselbe mitgelieferte CPython-3.13.15-Installation. Der Hilfsprozess lädt den Decoder aus pyLoad-ng 0.5.0b3.dev102 und seine Bibliotheken aus `components/dlc`. Ein Nutzerkonto zum Herunterladen wird während des Builds nicht benötigt.

### Die Plugin-Version dieser Ausgabe übernehmen

Mit dem Ordner `components` aus dem zugehörigen entpackten Windows-Download lässt sich die exakt mitgelieferte JDownloader- und Temurin-Version wiederverwenden. Der Build prüft beide SHA-256-Werte gegen den Quellcode.

```powershell
& .\build-anchorload\build_windows.ps1 -Components 'C:\Pfad\zum\Programm\components' -BuildDir '.\build-original'
```

Ohne diese Option bezieht das Skript die im Build hinterlegte, prüfsummengeprüfte Temurin-JRE und die offizielle JDownloader-Startdatei. Der Original-Updater lädt seine derzeit erhältliche JDownloader-Version. Ein lokaler Neubau enthält deshalb gegebenenfalls einen anderen Hoster-Stand. Das Skript berechnet den passenden Hash für die gebaute Anwendung und lässt die Quellen des Forks unverändert.

## Quellcode und Abhängigkeiten

- Der Quellstand von Ghost Downloader stammt von Commit `060ec53b2ecf158de46c9bd7ed718c06d345c339`. Der Quellbaum enthält den darauf aufbauenden AnchorLoad-Fork und seine Änderungen vom 1. Dezember 2026. Über das Projekt und die ursprünglichen Funktionen informiert die ursprüngliche README im Hauptordner. Die Lizenz des Forks steht in `LICENSE`. [Ghost Downloader](https://github.com/XiaoYouChR/Ghost-Downloader-3/tree/060ec53b2ecf158de46c9bd7ed718c06d345c339)
- In `app/hafen` liegen die eigene Oberfläche für Link- und DLC-Import, Kontoanbindungen und die Anbindung des lokalen Hoster-Managers. Der interne Ordnername stammt aus der Entwicklung. Die Build-Dateien und der C#-Launcher stehen in `build-anchorload`.
- `uv.lock` und `pyproject.toml` beschreiben die Abhängigkeiten der Oberfläche. `app/hafen/pyload-runtime-requirements.txt` enthält die Versionen der Importbibliotheken. Die Windows-Binärdateien der einzelnen Bibliotheken stammen aus diesen Paketen. Ihre Lizenztexte werden mit den zugehörigen Paketen ausgeliefert.
- `third-party/pyload_ng-0.5.0b3.dev102.tar.gz` enthält das unveränderte Quellpaket des lokalen DLC-Prozesses einschließlich seiner Projektlizenz AGPLv3. Seine SHA-256-Prüfsumme lautet `023cc58c31bf1a69db36c3777aafe04c340b5e554968b51ea82a829dfd481055`. [pyLoad auf PyPI](https://pypi.org/project/pyload-ng/0.5.0b3.dev102/#files)
- Der Original-Updater von JDownloader stellt die Hostersoftware bereit. Die mitgelieferten Bestands- und Prüfsummenangaben stehen in `build-anchorload/Hoster-Komponenten.txt`. Lizenztexte befinden sich im erzeugten Komponentenarchiv. [Entwicklerquellen von JDownloader](https://jdownloader.org/knowledge/wiki/development/get-started) · [JDownloader-Startdatei](https://installer.jdownloader.org/JDownloader.jar)
- Für den Hoster-Manager verwendet der Build die Windows-x64-JRE von Eclipse Temurin 17.0.21.1+2. Der Anbieter liefert seine Lizenztexte im Verzeichnis `legal` mit. [Eclipse-Adoptium-Release](https://github.com/adoptium/temurin17-binaries/releases/tag/jdk-17.0.21.1%2B2) · [Temurin-Quellen](https://github.com/adoptium/jdk17u)
- Die ursprüngliche Browsererweiterung ist ein eigenes Upstream-Projekt. Ihr vollständiger Quellbaum für Commit `97f6005bf06230338001d4b0458a959b722cb384` liegt in `browser_extension/upstream`. [Quellen des Browser-Submoduls](https://github.com/xifangczy/cat-catch/tree/97f6005bf06230338001d4b0458a959b722cb384)
