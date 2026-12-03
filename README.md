# AnchorLoad

AnchorLoad is an open-source fork of [Ghost Downloader 3 by XiaoYouChR](https://github.com/XiaoYouChR/Ghost-Downloader-3). Its Windows app combines standalone files with expandable DLC and Click’n’Load packages in one queue. It also adds automatic archive extraction, native hoster accounts and an optional JDownloader engine.

[Download for Windows x64](https://github.com/andreasboehlerstudio/AnchorLoad/releases/latest/download/AnchorLoad-Windows-x64.zip) · [Website in English](https://andreasboehlerstudio.github.io/AnchorLoad/en/) · [Website auf Deutsch](https://andreasboehlerstudio.github.io/AnchorLoad/) · [All release files](https://github.com/andreasboehlerstudio/AnchorLoad/releases/latest)

![AnchorLoad's queue with an expanded package and a file details panel](docs/anchorload/queue-open-en.webp)

## Get started

1. Extract the entire Windows ZIP and open **AnchorLoad.exe**. Python and the desktop runtime are included.
2. Paste a URL in **Eingang** and choose **Downloads vorbereiten**. For several hundred files, open a DLC container or select **Links gruppieren** to name a collection of pasted links.
3. Open **Downloads**, expand a package and select a file to see its status and details. Use the **Errors** filter to find failed links. Package membership survives an app restart.

## Downloads and accounts

| Workflow | What AnchorLoad does |
|---|---|
| Large files | Downloads byte ranges in parallel when the server supports them. Supports single-stream servers and resuming eligible downloads. |
| Mirrors | Tries alternative links for the same file and verifies the required SHA-256 before publishing it to the destination. |
| Hoster accounts | Resolves links through GoFile, DDownload or LinkSnappy. GoFile checks shares on start using a Premium API token. Credentials use the Windows Credential Manager. A native transfer can renew an expired link when the provider can supply a replacement. |
| DLC and plug-ins | Reads DLC files using the pyLoad decoder in an isolated helper process. The external DLC key service must be reachable. For additional hosters, the bundled JDownloader engine provides its original account manager and plug-ins. Provider availability and account limits vary. |
| YouTube | Downloads supported public videos. Optional media components can be installed from Settings. Joining the audio and video streams requires FFmpeg. |
| HLS and DASH | Paste the manifest URL in **Direct link**. The Windows full edition includes N_m3u8DL-RE and FFmpeg for direct use. |
| Music recording | Open a Spotify share link in the desktop app and record what plays on that PC in real time. Choose MP3, AAC, FLAC or WAV. Spytify provides the per-application recorder and encoder. |

The compact Windows edition fetches additional hoster components on first use. Both editions run locally. Place new releases in their own folder and retain your user profile.

## Source and build

The published Windows build is x64. The repository includes the AnchorLoad changes, build scripts and upstream license notices. Build instructions and release dependencies are in [ANCHORLOAD.md](ANCHORLOAD.md) and [THIRD_PARTY.md](THIRD_PARTY.md). The [upstream README](README.upstream.md) documents the underlying Ghost Downloader project.

## Support development

[GitHub Sponsors](https://github.com/sponsors/andreasboehlerstudio) · [Ko-fi](https://ko-fi.com/andreasboehler) · [PayPal](https://paypal.me/andyboehler)

AnchorLoad is distributed under [GPL-3.0](LICENSE). Third-party components retain their own licenses.
