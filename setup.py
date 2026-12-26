"""Wires the apps together after every start of TPCloud, changing only what isn't right yet:

- qBittorrent downloads into storage/downloads, and stops seeding at ratio 1.
- Sonarr and Radarr send downloads to qBittorrent, file them into storage/library and rename them,
  and tell Jellyfin to look again after every import. Radarr gets a 4K profile (quality.py).
- Prowlarr hands its indexers to Sonarr and Radarr (which indexers is each person's choice: none
  come with the module).
- Jellyfin gets past its first-run wizard with an account only TPCloud uses, an API key, and the
  two libraries.

Its own state (Jellyfin's key) goes to <data>/state.json, read by the API."""

import json
import os
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import quality  # noqa: E402
from common import HTTPError, api_key, base, downloads, library, log, read_state, request, secrets, wait_for, write_state  # noqa: E402

KEYS = {k: api_key(v) for k, v in secrets().items()}
JF_ADMIN = "tpcloud"
JF_CLIENT = 'MediaBrowser Client="TPMedia", Device="TPCloud", DeviceId="tpcloud-media-setup", Version="1.0"'


def arr(app: str, method: str, path: str, body=None):
    version = "v1" if app == "prowlarr" else "v3"
    return request(method, f"{base(app)}/api/{version}{path}", body, headers={"X-Api-Key": KEYS[app]})


SECRET_FIELDS = {"apiKey", "password"}


def same(item: dict, values: dict) -> bool:
    """Whether an app's item already has these values (its secrets come back masked: not compared)."""
    current = {f["name"]: f.get("value") for f in item.get("fields", [])}
    return all(current.get(k) == v for k, v in values.items() if k not in SECRET_FIELDS and k in current)


def set_fields(item: dict, **values) -> dict:
    for f in item.get("fields", []):
        if f["name"] in values:
            f["value"] = values[f["name"]]
    return item


# ── qBittorrent ──────────────────────────────────────────────────────────────────────────

def qbittorrent() -> None:
    wait_for(f"{base('qbittorrent')}/api/v2/app/version")
    prefs = {
        "save_path": downloads("complete"),
        "temp_path_enabled": True,
        "temp_path": downloads("incomplete"),
        "max_ratio_enabled": True,
        "max_ratio": 1.0,
        "max_ratio_act": 0,
        "web_ui_address": "127.0.0.1",
        "bypass_local_auth": True,
        "web_ui_host_header_validation_enabled": False,
    }
    current = request("GET", f"{base('qbittorrent')}/api/v2/app/preferences")
    changed = {k: v for k, v in prefs.items() if current.get(k) != v}
    if changed:
        request("POST", f"{base('qbittorrent')}/api/v2/app/setPreferences", form={"json": json.dumps(changed)})
        log("qbittorrent: downloads in", downloads("complete"))


# ── Sonarr and Radarr ────────────────────────────────────────────────────────────────────

def arr_app(app: str, kind: str, category: str, category_field: str) -> None:
    wait_for(f"{base(app)}/api/v3/system/status", headers={"X-Api-Key": KEYS[app]})
    folder = library(kind)
    if not any(r["path"].rstrip("/") == folder for r in arr(app, "GET", "/rootfolder")):
        arr(app, "POST", "/rootfolder", {"path": folder})
        log(f"{app}: root folder {folder}")
    if not any(c["implementation"] == "QBittorrent" for c in arr(app, "GET", "/downloadclient")):
        schema = next(s for s in arr(app, "GET", "/downloadclient/schema") if s["implementation"] == "QBittorrent")
        schema.update(name="qBittorrent", enable=True, priority=1)
        set_fields(schema, host="127.0.0.1", port=int(base("qbittorrent").rsplit(":", 1)[1]), **{category_field: category})
        arr(app, "POST", "/downloadclient", schema)
        log(f"{app}: qBittorrent as its download client")
    naming = arr(app, "GET", "/config/naming")
    flag = "renameMovies" if app == "radarr" else "renameEpisodes"
    if not naming.get(flag):
        naming[flag] = True
        arr(app, "PUT", f"/config/naming/{naming['id']}", naming)


def adopt(app: str, kind: str) -> None:
    """Folders already in the library (a library brought along, films copied by hand) that Radarr or
    Sonarr don't know: looked up by their «Title (Year)» name and added as they are, nothing searched
    for or downloaded again."""
    import re
    folder = library(kind)
    try:
        names = sorted(n for n in os.listdir(folder) if os.path.isdir(os.path.join(folder, n)))
    except OSError:
        return
    what = "movie" if app == "radarr" else "series"
    known = {i["path"].rstrip("/") for i in arr(app, "GET", f"/{what}")}
    for name in names:
        path = os.path.join(folder, name)
        if path in known:
            continue
        m = re.match(r"^(.*?)\s*\((\d{4})\)", name)
        title, year = (m.group(1), int(m.group(2))) if m else (name, None)
        try:
            found = arr(app, "GET", f"/{what}/lookup?term={urllib.parse.quote(title)}")
        except HTTPError:
            continue
        pick = next((f for f in found if year is None or f.get("year") == year), None)
        if not pick or pick.get("id"):
            log(f"{app}: couldn't match {name}")
            continue
        profiles = arr(app, "GET", "/qualityprofile")
        pick.update(path=path, qualityProfileId=next((p["id"] for p in profiles if p["name"] == "HD-1080p"), profiles[0]["id"]), monitored=True)
        if app == "radarr":
            pick.update(minimumAvailability="released", addOptions={"searchForMovie": False})
        else:
            pick.update(seasonFolder=True, addOptions={"searchForMissingEpisodes": False, "monitor": "existing"})
        try:
            arr(app, "POST", f"/{what}", pick)
            log(f"{app}: adopted {name}")
        except HTTPError as e:
            log(f"{app}: couldn't adopt {name}: {e}")


def jellyfin_connect(app: str, jf_key: str) -> None:
    """Sonarr/Radarr's «Emby / Jellyfin» connection: a library refresh after every import."""
    existing = [n for n in arr(app, "GET", "/notification") if n["implementation"] == "MediaBrowser"]
    jf = urllib.parse.urlsplit(base("jellyfin"))
    values = dict(host="127.0.0.1", port=jf.port, useSsl=False, apiKey=jf_key, notify=False, updateLibrary=True, urlBase=jf.path)
    if existing:
        n = existing[0]
        if same(n, values):
            return
        set_fields(n, **values)
        arr(app, "PUT", f"/notification/{n['id']}", n)
    else:
        schema = next(s for s in arr(app, "GET", "/notification/schema") if s["implementation"] == "MediaBrowser")
        schema.update(name="Jellyfin", onDownload=True, onUpgrade=True, onRename=True, onMovieDelete=True, onSeriesDelete=True, onEpisodeFileDelete=True, onMovieFileDelete=True)
        set_fields(schema, **values)
        arr(app, "POST", "/notification", schema)
    log(f"{app}: tells Jellyfin to look again after imports")


# ── Prowlarr ─────────────────────────────────────────────────────────────────────────────

def prowlarr() -> None:
    wait_for(f"{base('prowlarr')}/api/v1/system/status", headers={"X-Api-Key": KEYS["prowlarr"]})
    apps = {a["implementation"]: a for a in arr("prowlarr", "GET", "/applications")}
    for app in ("sonarr", "radarr"):
        impl = app.capitalize()
        values = dict(prowlarrUrl=base("prowlarr"), baseUrl=base(app), apiKey=KEYS[app])
        if impl in apps:
            a = apps[impl]
            if same(a, values):
                continue
            set_fields(a, **values)
            arr("prowlarr", "PUT", f"/applications/{a['id']}", a)
        else:
            schema = next(s for s in arr("prowlarr", "GET", "/applications/schema") if s["implementation"] == impl)
            schema.update(name=impl, syncLevel="fullSync")
            set_fields(schema, **values)
            arr("prowlarr", "POST", "/applications", schema)
        log(f"prowlarr: hands its indexers to {app}")


# ── Jellyfin ─────────────────────────────────────────────────────────────────────────────

def jf(method: str, path: str, body=None, token: str | None = None):
    auth = JF_CLIENT + (f', Token="{token}"' if token else "")
    return request(method, f"{base('jellyfin')}{path}", body, headers={"Authorization": auth})


def jellyfin() -> str:
    wait_for(f"{base('jellyfin')}/System/Info/Public", timeout=900)
    password = secrets()["jellyfin"]
    info = jf("GET", "/System/Info/Public")
    if not info.get("StartupWizardCompleted"):
        jf("POST", "/Startup/Configuration", {"UICulture": "es-ES", "MetadataCountryCode": "ES", "PreferredMetadataLanguage": "es"})
        jf("GET", "/Startup/User")
        jf("POST", "/Startup/User", {"Name": JF_ADMIN, "Password": password})
        jf("POST", "/Startup/RemoteAccess", {"EnableRemoteAccess": True, "EnableAutomaticPortMapping": False})
        jf("POST", "/Startup/Complete")
        log("jellyfin: first-run wizard done")
    token = jf("POST", "/Users/AuthenticateByName", {"Username": JF_ADMIN, "Pw": password})["AccessToken"]
    # TPCloud's own account: never on Jellyfin's sign-in screen.
    me = jf("GET", "/Users/Me", token=token)
    if not me["Policy"].get("IsHidden"):
        policy = me["Policy"]
        policy["IsHidden"] = True
        jf("POST", f"/Users/{me['Id']}/Policy", policy, token=token)

    state = read_state()
    keys = jf("GET", "/Auth/Keys", token=token).get("Items", [])
    key = next((k["AccessToken"] for k in keys if k.get("AppName") == "TPCloud Media"), None)
    if not key:
        jf("POST", "/Auth/Keys?app=" + urllib.parse.quote("TPCloud Media"), token=token)
        keys = jf("GET", "/Auth/Keys", token=token).get("Items", [])
        key = next(k["AccessToken"] for k in keys if k.get("AppName") == "TPCloud Media")
        log("jellyfin: API key made")
    if state.get("jellyfin_key") != key:
        state["jellyfin_key"] = key
        write_state(state)

    folders = jf("GET", "/Library/VirtualFolders", token=token)
    have = {p.rstrip("/") for f in folders for p in f.get("Locations", [])}
    for name, kind, ctype in (("Películas", "movies", "movies"), ("Series", "series", "tvshows")):
        path = library(kind)
        if path in have:
            continue
        query = urllib.parse.urlencode({"name": name, "collectionType": ctype, "paths": path, "refreshLibrary": "true"})
        options = {"LibraryOptions": {"EnableRealtimeMonitor": True, "PreferredMetadataLanguage": "es", "MetadataCountryCode": "ES",
                                      "PathInfos": [{"Path": path}]}}
        jf("POST", f"/Library/VirtualFolders?{query}", options, token=token)
        log(f"jellyfin: library {name} at {path}")

    # Fast transcode defaults for servers without a hardware video encoder (e.g. Raspberry Pi 5):
    # ultrafast x264 preset, segment cleanup, throttling, and no CPU-bound software HDR tonemapping.
    try:
        enc = jf("GET", "/System/Configuration/encoding", token=token)
        hw = str(enc.get("HardwareAccelerationType") or "").strip().lower() if isinstance(enc, dict) else ""
        if isinstance(enc, dict) and hw in ("", "none"):
            desired = {
                "EncoderPreset": "ultrafast",
                "EnableThrottling": True,
                "EnableSegmentDeletion": True,
                "EnableTonemapping": False,
                "EnableVppTonemapping": False,
            }
            changed = False
            for k, v in desired.items():
                if k in enc and enc[k] != v:
                    enc[k] = v
                    changed = True
            if changed:
                jf("POST", "/System/Configuration/encoding", enc, token=token)
                log("jellyfin: tuned software transcoding for fast startup")
    except Exception as e:
        log(f"jellyfin: skipped encoding tuning: {e}")

    # Lower stock resume thresholds (default 5% / 300s discards the first ~6 min of a 2h film)
    # so playback position is saved reliably across TV apps and the web player.
    try:
        cfg = jf("GET", "/System/Configuration", token=token)
        if isinstance(cfg, dict):
            changed = False
            if cfg.get("MinResumePct") == 5:
                cfg["MinResumePct"] = 1
                changed = True
            if cfg.get("MaxResumePct") == 90:
                cfg["MaxResumePct"] = 95
                changed = True
            if cfg.get("MinResumeDurationSeconds") == 300:
                cfg["MinResumeDurationSeconds"] = 60
                changed = True
            if changed:
                jf("POST", "/System/Configuration", cfg, token=token)
                log("jellyfin: tuned resume thresholds (1%..95%, min 60s)")
    except Exception as e:
        log(f"jellyfin: skipped resume tuning: {e}")

    return key


def main() -> None:
    qbittorrent()
    arr_app("radarr", "movies", "radarr", "movieCategory")
    quality.ensure(arr)
    arr_app("sonarr", "series", "tv-sonarr", "tvCategory")
    prowlarr()
    key = jellyfin()
    for app in ("radarr", "sonarr"):
        jellyfin_connect(app, key)
    adopt("radarr", "movies")
    adopt("sonarr", "series")
    log("media: everything is wired")


if __name__ == "__main__":
    try:
        main()
    except HTTPError as e:
        log(f"setup failed: {e}")
        sys.exit(1)
