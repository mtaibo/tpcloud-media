<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./assets/hero-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="./assets/hero-light.svg" />
  <img alt="TPMedia: Films and series on my own server, from request to playing." src="./assets/hero-light.svg" width="840" />
</picture>

<p>
  <a href="https://github.com/mtaibo/tpcloud"><strong>TPCloud</strong></a> &nbsp;·&nbsp;
  <a href="https://tpcloud.migueltaibo.com">tpcloud.migueltaibo.com</a> &nbsp;·&nbsp;
  <a href="https://github.com/mtaibo/tpmedia/releases">Releases</a>
</p>

Films and series on my own server, from asking for a title to watching it. This is [TPCloud](https://github.com/mtaibo/tpcloud)'s first external module: one command installs Jellyfin, Sonarr, Radarr, Prowlarr and qBittorrent from their official builds, wires them together and serves them under `/media`, on the same address and sign-in as everything else.

<p>
  <sub>
    <strong>Contents</strong> &nbsp;·&nbsp;
    <a href="#why-i-built-it">Why I built it</a> &nbsp;·&nbsp;
    <a href="#what-it-does">What it does</a> &nbsp;·&nbsp;
    <a href="#architecture">Architecture</a> &nbsp;·&nbsp;
    <a href="#how-it-was-built">How it was built</a> &nbsp;·&nbsp;
    <a href="#how-to-run">How to run</a>
  </sub>
</p>

## Why I built it

I first set these apps up by hand on my Raspberry Pi, and they worked, but each one had its own settings, port and login. I wanted the whole thing as a single plug and play piece of my cloud.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./assets/why-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="./assets/why-light.svg" />
  <img alt="Why TPMedia was built: one command, one sign-in, playback without re-encoding, and an archive that survives uninstalling." src="./assets/why-light.svg" width="840" />
</picture>

## What it does

Ask for a film or a series and it is searched in the indexers you added, downloaded, renamed, filed into the library and ready to play on any device. The module ships no indexers: which ones to use is each person's choice.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./assets/flow-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="./assets/flow-light.svg" />
  <img alt="How TPMedia works: request a title, Prowlarr searches your indexers, qBittorrent downloads and Radarr or Sonarr file it, Jellyfin plays it." src="./assets/flow-light.svg" width="840" />
</picture>

<br/>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./assets/pillars-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="./assets/pillars-light.svg" />
  <img alt="TPMedia pillars: Watch, Explore, Archive and Uninstall." src="./assets/pillars-light.svg" width="840" />
</picture>

## Architecture

TPCloud reads the manifest, downloads each app, runs it on `127.0.0.1` and puts its gateway in front. Sonarr, Radarr, Prowlarr and qBittorrent are only for admins, while Jellyfin's API also answers phones and TVs directly. Downloads and library share one disk, so finished files are hard-linked instead of copied.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./assets/architecture-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="./assets/architecture-light.svg" />
  <img alt="TPMedia repository architecture across the manifest, setup, backend and Media page." src="./assets/architecture-light.svg" width="840" />
</picture>

<p>
  <sub>
    <strong>Browse</strong> &nbsp;·&nbsp;
    <a href="tpcloud-module.json">tpcloud-module.json</a> &nbsp;·&nbsp;
    <a href="run.py">run.py</a> &nbsp;·&nbsp;
    <a href="setup.py">setup.py</a> &nbsp;·&nbsp;
    <a href="jellyfin.py">jellyfin.py</a> &nbsp;·&nbsp;
    <a href="api/">api</a> &nbsp;·&nbsp;
    <a href="discover.py">discover.py</a> &nbsp;·&nbsp;
    <a href="remux.py">remux.py</a> &nbsp;·&nbsp;
    <a href="subtitles.py">subtitles.py</a> &nbsp;·&nbsp;
    <a href="archive.py">archive.py</a> &nbsp;·&nbsp;
    <a href="uninstall.py">uninstall.py</a> &nbsp;·&nbsp;
    <a href="web-src/">web-src</a>
  </sub>
</p>

## How it was built

Started on 22 December 2026 as the project that shaped TPCloud's external modules, alongside Claude. Most of the work since then has gone into playback: getting 4K HDR Blu-rays to reach browsers and TVs untouched from a Raspberry Pi 5. The archive and its ratings arrived in `v0.3.0`.

## How to run

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./assets/run-server-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="./assets/run-server-light.svg" />
  <img alt="01 Server: add the module, add your indexers in Prowlarr, open /media." src="./assets/run-server-light.svg" width="840" />
</picture>

```bash
sudo tpcloud module add mtaibo/tpmedia
```

To update it later:

```bash
sudo tpcloud module update media
```

`sudo tpcloud module remove media` turns it off and never deletes the library. To set up a TPCloud server first, see **[tpcloud.migueltaibo.com](https://tpcloud.migueltaibo.com)**.

---

<sub>Part of <a href="https://www.migueltaibo.com">migueltaibo.com</a> &nbsp;·&nbsp; <a href="https://github.com/mtaibo">GitHub</a> &nbsp;·&nbsp; <a href="https://github.com/mtaibo/tpcloud">TPCloud</a></sub>
