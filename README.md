# TPMedia

<p>
  <a href="https://github.com/mtaibo/tpcloud">TPCloud</a> &nbsp;·&nbsp;
  <a href="https://tpcloud.migueltaibo.com">tpcloud.migueltaibo.com</a> &nbsp;·&nbsp;
  <a href="https://www.migueltaibo.com">migueltaibo.com</a>
</p>

Films and series on my own server, from asking for a title to watching it. This is TPCloud's first external module: one command installs Jellyfin, Sonarr, Radarr, Prowlarr and qBittorrent from their official builds, wires them together and serves them under `/media` on the same address and sign-in as the rest of TPCloud.

## What it does

Ask for a film or a series, it gets found through the indexers you add to Prowlarr, downloaded by qBittorrent, renamed and filed by Radarr or Sonarr into the library, and Jellyfin picks it up to play on any device. TPCloud manages every account: the apps behind it have no logins of their own (only TPCloud admins reach Sonarr, Radarr, Prowlarr and qBittorrent), and Jellyfin, which phones and TVs talk to directly, gets its users from TPCloud's.

Everything watched goes to an archive with a rating out of five stars, where it was left and its poster. Uninstalling a title deletes it and its download from the disk and keeps that record, so downloading it again picks up where it was.

The module ships no indexers: which ones to use is each person's choice.

## How it works

- `tpcloud-module.json` says what TPCloud downloads (each app's official Linux build for arm64 or x86-64, checked by sha256), which processes it runs, the paths under `/media` and who may open each one.
- `run.py` writes the settings TPCloud owns into each app's config before starting it: 127.0.0.1 and its own port, its URL base, sign-in left to TPCloud, a fixed API key, no self-updates.
- `setup.py` runs after every start and only changes what isn't right yet: qBittorrent's folders, Sonarr and Radarr's library, download client and Jellyfin refresh, Prowlarr's links to both, and Jellyfin's first-run wizard and libraries.
- `jellyfin.py` gives every TPCloud account a Jellyfin user of its own (random password, admin as in TPCloud, hidden from Jellyfin's sign-in screen, removed with the account).
- `api/server.py` and `discover.py` are the Media page's backend, behind TPCloud's sign-in: what to watch, full film and series libraries, series episodes, Netflix-style recommendations (Radarr's discover proxy + optional TMDB API for genres, personalised picks and regional streaming platforms), live Prowlarr indexer availability with disk caching, search and requests, downloads, persistent disk-cached posters and backdrops, and per-device Jellyfin sessions for browsers, phones and TVs.
- `remux.py` turns Blu-ray streams into MKV without re-encoding, with the film's own English track first, and `subtitles.py` reads a disc's picture subtitles with Tesseract into an `.en.srt` beside the video. Everything starts in English with English subtitles, as text, so showing them never re-encodes the video.
- `archive.py` keeps each account's archive in its own SQLite file, copying progress from Jellyfin every minute (TVs included) and giving it back when an uninstalled title returns. `uninstall.py` removes the library file, Radarr's or Sonarr's entry and the download it was hard-linked to, unless that download also holds something else.
- `web-src/` is the Media page (Vue, built with TPCloud's own `web/ui` and `AppSidebar`): Home, Films, Series, Archive, Explore (Full catalog & In my indexers modes, genre/rating/era filters and "What to watch?"), Search, Downloads and Settings, plus an integrated fullscreen player backed by Jellyfin's Direct Play and HLS streaming engine (`hls.js`) without showing Jellyfin's native UI.
- Jellyfin needs fontconfig and freetype, which servers often lack: the module brings Debian's (bookworm) and gives them to Jellyfin alone, so nothing gets installed on the system.

Everything lives in one storage folder (by default `media/` on TPCloud's files disk, included in its backups): `downloads/` and `library/{movies,series}`, on the same disk so finished downloads are hard-linked into the library instead of copied. Native web consoles (`/media/jellyfin/web`, Sonarr, Radarr, Prowlarr, qBittorrent) are restricted to TPCloud admins, while Jellyfin's API and streaming work over both local and public TPCloud addresses so phones, browsers and TVs work anywhere.

## How to run

On a TPCloud server (0.11.1 or newer):

```bash
sudo tpcloud module add mtaibo/tpmedia
```

Then open `/media/` on your TPCloud address. `sudo tpcloud module update media` updates it, `sudo tpcloud module remove media` turns it off (the library is never deleted).
