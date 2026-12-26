"""Media's own API, behind TPCloud's sign-in at /media/api: what the Media page reads and does. The
gateway says who's asking (X-TPCloud-User-Id, X-TPCloud-Admin); the apps are on 127.0.0.1.

GET  /api/status                 the apps, the disk, downloads count, and admin-only links
GET  /api/home                   that person's «continue watching» and latest movies/series (disk-cached)
GET  /api/library?kind=          full movies or series library (disk-cached)
GET  /api/item/<id>              full details for a movie or series (including seasons & episodes)
DELETE /api/item/<id>            admin-only: uninstall it (files, download, Radarr/Sonarr, Jellyfin), record kept
POST /api/item/<id>/played       {played: bool}: mark watched or unwatched
GET  /api/archive                everything that person has seen, started or kept, with their ratings
GET  /api/archive/<id>           one of them, and whether it's being downloaded again
DELETE /api/archive/<id>         forget it (only what isn't installed)
POST /api/rate                   {rating: 1-10 | null, and item_id | archive_id | kind + tmdb_id/tvdb_id}
GET  /api/art/<kind>/<id>        cached posters, backdrops and episode thumbs (served from disk)
GET  /api/search?q=              films (Radarr) and series (Sonarr) to ask for, with library match
POST /api/request                {kind: movie|series, id}: ask for one (added and searched for)
POST /api/quality                {films: 4k|1080p}: admin-only, what new films are asked for in
GET  /api/downloads              what's downloading now
GET  /api/image?u=               posters from TMDB/TheTVDB for search results, cached on disk
GET  /api/jellyfin/session       per-device Jellyfin session for the integrated web player
POST /api/jellyfin/quickconnect  {code}: approve a phone or TV
GET  /api/jellyfin/credentials   that person's Jellyfin user and password (for Infuse / native apps)
"""

from __future__ import annotations

import hashlib
import json
import os
import queue as pyqueue
import re
import shutil
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import archive  # noqa: E402
import discover  # noqa: E402
import jellyfin  # noqa: E402
import quality  # noqa: E402
import remux  # noqa: E402
import subtitles  # noqa: E402
import uninstall  # noqa: E402
from common import DATA, PREFIX, STORAGE, HTTPError, accounts, api_key, base, library, log, port, request, secrets  # noqa: E402

KEYS = {k: api_key(v) for k, v in secrets().items()}
IMAGE_HOSTS = {"image.tmdb.org", "artworks.thetvdb.com", "assets.fanart.tv"}
IMAGE_CACHE = os.path.join(DATA, "cache", "images")
ART_CACHE = os.path.join(DATA, "cache", "art")
CATALOG_CACHE = os.path.join(DATA, "cache", "catalog")
ART_SOURCES_FILE = os.path.join(DATA, "cache", "art_sources.json")

_accounts = {"at": 0.0, "list": []}
_accounts_lock = threading.Lock()

_arr_art = {"at": 0.0, "by_tmdb": {}, "by_tvdb": {}, "by_title": {}}
_arr_art_lock = threading.Lock()

_art_sources = None
_art_sources_lock = threading.RLock()

_jf_index = {"by_tmdb": {}, "by_tvdb": {}}
_jf_index_lock = threading.Lock()

_deleted_ids: dict[str, float] = {}
_deleted_lock = threading.Lock()

_warm_queue: pyqueue.Queue = pyqueue.Queue(maxsize=400)
_warm_seen: set[tuple[str, str]] = set()
_warm_lock = threading.Lock()

SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def account(user_id: str) -> dict | None:
    """TPCloud's account for an id, from auth (kept a minute)."""
    with _accounts_lock:
        if time.time() - _accounts["at"] > 60 or not any(str(a["id"]) == user_id for a in _accounts["list"]):
            _accounts["list"] = accounts()
            _accounts["at"] = time.time()
        return next((a for a in _accounts["list"] if str(a["id"]) == user_id), None)


def arr(app: str, method: str, path: str, body=None, timeout: float = 30):
    version = "v1" if app == "prowlarr" else "v3"
    return request(method, f"{base(app)}/api/{version}{path}", body, headers={"X-Api-Key": KEYS[app]}, timeout=timeout)


def up(app: str) -> bool:
    paths = {"jellyfin": "/System/Info/Public", "qbittorrent": "/api/v2/app/version"}
    try:
        if app in paths:
            request("GET", base(app) + paths[app], timeout=3)
        else:
            arr(app, "GET", "/system/status", timeout=3)
        return True
    except Exception:
        return False


def proxied(url: str | None) -> str | None:
    if not url:
        return None
    host = urllib.parse.urlsplit(url).hostname or ""
    # TMDB's «original» posters weigh ~700 KB; 342 px wide is plenty for a card.
    url = url.replace("image.tmdb.org/t/p/original/", "image.tmdb.org/t/p/w342/")
    return f"{PREFIX}/api/image?u={urllib.parse.quote(url, safe='')}" if host in IMAGE_HOSTS else None


def poster(item: dict) -> str | None:
    images = item.get("images") or []
    pick = next((i for i in images if i.get("coverType") == "poster"), None)
    return proxied(pick and (pick.get("remoteUrl") or pick.get("url")))


def profile_id(app: str) -> int:
    return quality.profile_id(arr(app, "GET", "/qualityprofile"), app)


def arr_queue(app: str) -> list:
    return arr(app, "GET", "/queue?pageSize=100&includeUnknownMovieItems=false" if app == "radarr" else "/queue?pageSize=100").get("records", [])


# ── Persistent art & catalog caching (independent of Jellyfin once cached) ───────────────

def _sniff_image_type(data: bytes) -> str:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


def _load_art_sources() -> dict:
    global _art_sources
    with _art_sources_lock:
        if _art_sources is None:
            try:
                with open(ART_SOURCES_FILE) as f:
                    _art_sources = json.load(f)
            except (OSError, ValueError):
                _art_sources = {}
        return _art_sources


def _remember_art_sources(entries: dict) -> None:
    if not entries:
        return
    with _art_sources_lock:
        cur = _load_art_sources()
        changed = False
        for k, v in entries.items():
            if cur.get(k) != v:
                cur[k] = v
                changed = True
        if changed:
            os.makedirs(os.path.dirname(ART_SOURCES_FILE), exist_ok=True)
            tmp = ART_SOURCES_FILE + ".tmp"
            with open(tmp, "w") as f:
                json.dump(cur, f)
            os.replace(tmp, ART_SOURCES_FILE)


def _refresh_arr_art(force: bool = False) -> dict:
    """Indexes Radarr and Sonarr's local MediaCover files and TMDB/TVDB remote URLs so posters
    and backdrops can be cached directly without relying on Jellyfin."""
    with _arr_art_lock:
        if not force and time.time() - _arr_art["at"] < 300:
            return _arr_art
        by_tmdb, by_tvdb, by_title = {}, {}, {}
        for app, endpoint, kind in (("radarr", "/movie", "movie"), ("sonarr", "/series", "series")):
            try:
                items = arr(app, "GET", endpoint, timeout=8) or []
            except Exception:
                continue
            for it in items:
                aid = it.get("id")
                imgs = it.get("images") or []
                p_obj = next((x for x in imgs if x.get("coverType") == "poster"), None)
                b_obj = next((x for x in imgs if x.get("coverType") == "fanart"), None)
                p_url = p_obj and (p_obj.get("remoteUrl") or "")
                b_url = b_obj and (b_obj.get("remoteUrl") or "")
                if p_url:
                    p_url = p_url.replace("image.tmdb.org/t/p/original/", "image.tmdb.org/t/p/w500/")
                if b_url:
                    b_url = b_url.replace("image.tmdb.org/t/p/original/", "image.tmdb.org/t/p/w1280/")
                info = {
                    "app": app,
                    "arr_id": aid,
                    "poster_url": p_url or None,
                    "backdrop_url": b_url or None,
                }
                if it.get("tmdbId"):
                    by_tmdb[str(it["tmdbId"])] = info
                if it.get("tvdbId"):
                    by_tvdb[str(it["tvdbId"])] = info
                title = (it.get("title") or "").strip().lower()
                if title:
                    by_title[(kind, title, it.get("year"))] = info
                    by_title.setdefault((kind, title, None), info)
        _arr_art.update(
            at=time.time() if (by_tmdb or by_tvdb) else time.time() - 285,
            by_tmdb=by_tmdb,
            by_tvdb=by_tvdb,
            by_title=by_title,
        )
        return _arr_art


def _art_path(kind: str, item_id: str) -> str:
    return os.path.join(ART_CACHE, f"{kind}_{item_id}.img")


def _fetch_remote_image(url: str) -> bytes | None:
    if not url or not url.startswith("https://"):
        return None
    if (urllib.parse.urlsplit(url).hostname or "") not in IMAGE_HOSTS:
        return None
    req = urllib.request.Request(url, headers={"User-Agent": "TPMedia"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            kind = r.headers.get("Content-Type", "")
            if not kind.startswith("image/"):
                return None
            data = r.read(6 * 1024 * 1024)
            return data if len(data) > 100 else None
    except Exception:
        return None


def _fetch_jellyfin_image(item_id: str, jf_type: str, query: str) -> bytes | None:
    url = f"{base('jellyfin')}/Items/{item_id}/Images/{jf_type}?{query}"
    headers = {"Authorization": jellyfin.CLIENT.format(who="art") + f', Token="{jellyfin.api_key()}"'}
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            kind = r.headers.get("Content-Type", "")
            if not kind.startswith("image/"):
                return None
            data = r.read(6 * 1024 * 1024)
            return data if len(data) > 100 else None
    except Exception:
        return None


def _read_local_arr_cover(info: dict, kind: str) -> bytes | None:
    if not info or not info.get("arr_id"):
        return None
    cover_name = "poster" if kind == "poster" else "fanart"
    folder = os.path.join(DATA, info["app"], "MediaCover", str(info["arr_id"]))
    for suffix in (f"{cover_name}-500.jpg", f"{cover_name}.jpg", f"{cover_name}.png"):
        path = os.path.join(folder, suffix)
        if os.path.isfile(path):
            try:
                with open(path, "rb") as f:
                    data = f.read(6 * 1024 * 1024)
                if len(data) > 100:
                    return data
            except OSError:
                pass
    return None


def _lookup_arr_info(meta: dict | None) -> dict | None:
    if not meta:
        return None
    idx = _refresh_arr_art()
    if meta.get("tmdb") and str(meta["tmdb"]) in idx["by_tmdb"]:
        return idx["by_tmdb"][str(meta["tmdb"])]
    if meta.get("tvdb") and str(meta["tvdb"]) in idx["by_tvdb"]:
        return idx["by_tvdb"][str(meta["tvdb"])]
    title = (meta.get("name") or "").strip().lower()
    kind = meta.get("kind") or "movie"
    return idx["by_title"].get((kind, title, meta.get("year"))) or idx["by_title"].get((kind, title, None))


def _save_art(kind: str, item_id: str, data: bytes) -> None:
    os.makedirs(ART_CACHE, exist_ok=True)
    path = _art_path(kind, item_id)
    tmp = f"{path}.{threading.get_ident()}.tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def get_art(kind: str, item_id: str) -> tuple[bytes, str] | None:
    """Returns cached artwork bytes from disk, populating from Radarr/Sonarr/TMDB first and
    falling back to Jellyfin once on a cache miss."""
    if kind not in ("poster", "backdrop", "thumb") or not SAFE_ID_RE.match(item_id):
        raise ValueError("Invalid artwork request")
    path = _art_path(kind, item_id)
    if os.path.isfile(path):
        try:
            with open(path, "rb") as f:
                data = f.read()
            if data:
                return data, _sniff_image_type(data)
        except OSError:
            pass

    meta = _load_art_sources().get(item_id)
    data = None

    if kind in ("poster", "backdrop"):
        # 1. Try Radarr / Sonarr local MediaCover or TMDB/TVDB remote URL first (zero Jellyfin dependency).
        arr_info = _lookup_arr_info(meta)
        if arr_info:
            data = _read_local_arr_cover(arr_info, kind)
            if not data:
                url_key = "poster_url" if kind == "poster" else "backdrop_url"
                data = _fetch_remote_image(arr_info.get(url_key))
        # 2. Fallback: fetch once from Jellyfin on 127.0.0.1 and persist to disk.
        if not data:
            if kind == "poster":
                data = _fetch_jellyfin_image(item_id, "Primary", "maxHeight=600&quality=90")
            else:
                data = _fetch_jellyfin_image(item_id, "Backdrop", "maxWidth=1280&quality=85")
                if not data:
                    data = _fetch_jellyfin_image(item_id, "Thumb", "maxWidth=1280&quality=85")
        # 3. For backdrop, fall back to poster if no wide art exists.
        if not data and kind == "backdrop":
            fallback = get_art("poster", item_id)
            if fallback:
                return fallback
    else:
        # Episode thumb: Jellyfin episode Primary first, else series backdrop/poster.
        data = _fetch_jellyfin_image(item_id, "Primary", "maxWidth=640&quality=85")
        if not data and meta and meta.get("series_id"):
            return get_art("backdrop", meta["series_id"])

    if not data:
        return None
    _save_art(kind, item_id, data)
    return data, _sniff_image_type(data)


def _schedule_art_warm(pairs: list[tuple[str, str]]) -> None:
    for kind, item_id in pairs:
        if not SAFE_ID_RE.match(item_id) or os.path.isfile(_art_path(kind, item_id)):
            continue
        key = (kind, item_id)
        with _warm_lock:
            if key in _warm_seen:
                continue
            _warm_seen.add(key)
        try:
            _warm_queue.put_nowait(key)
        except pyqueue.Full:
            break


def _art_warmer_loop() -> None:
    while True:
        kind, item_id = _warm_queue.get()
        try:
            get_art(kind, item_id)
        except Exception:
            pass
        finally:
            _warm_queue.task_done()


def _read_catalog_cache(name: str):
    path = os.path.join(CATALOG_CACHE, f"{name}.json")
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write_catalog_cache(name: str, payload: dict) -> None:
    os.makedirs(CATALOG_CACHE, exist_ok=True)
    path = os.path.join(CATALOG_CACHE, f"{name}.json")
    tmp = f"{path}.{threading.get_ident()}.tmp"
    with open(tmp, "w") as f:
        json.dump(payload, f)
    os.replace(tmp, path)


# ── Serialization helpers ────────────────────────────────────────────────────────────────

def _art_url(kind: str, item_id: str, tag: str | None = None) -> str:
    q = f"?v={urllib.parse.quote(tag, safe='')}" if tag else ""
    return f"{PREFIX}/api/art/{kind}/{item_id}{q}"


def card(item: dict, sources_out: dict | None = None, warm_out: list | None = None) -> dict:
    item_type = item.get("Type") or ""
    kind = "series" if item_type in ("Series", "Episode", "Season") else "movie"
    is_episode = item_type == "Episode"
    art_id = item.get("SeriesId") if is_episode and item.get("SeriesId") else item["Id"]
    data = item.get("UserData") or {}
    providers = item.get("ProviderIds") or {}
    tags = item.get("ImageTags") or {}
    backdrops = item.get("BackdropImageTags") or item.get("ParentBackdropImageTags") or []
    p_tag = tags.get("Primary") if not is_episode else item.get("SeriesPrimaryImageTag")
    b_tag = backdrops[0] if backdrops else None

    runtime_ticks = item.get("RunTimeTicks") or 0
    pos_ticks = data.get("PlaybackPositionTicks") or 0
    runtime_min = round(runtime_ticks / 600_000_000) if runtime_ticks else None
    remaining_min = max(1, round((runtime_ticks - pos_ticks) / 600_000_000)) if (runtime_ticks and pos_ticks and runtime_ticks > pos_ticks) else None

    if sources_out is not None:
        sources_out[art_id] = {
            "kind": kind,
            "name": item.get("SeriesName") or item.get("Name"),
            "year": item.get("ProductionYear"),
            "tmdb": providers.get("Tmdb"),
            "tvdb": providers.get("Tvdb"),
        }
        if is_episode:
            sources_out[item["Id"]] = {"kind": "episode", "series_id": art_id, "name": item.get("Name")}
    if warm_out is not None:
        warm_out.append(("poster", art_id))
        if is_episode or b_tag:
            warm_out.append(("backdrop", art_id))
        if is_episode:
            warm_out.append(("thumb", item["Id"]))

    if providers.get("Tmdb") and kind == "movie":
        with _jf_index_lock:
            _jf_index["by_tmdb"][str(providers["Tmdb"])] = item["Id"]
    if providers.get("Tvdb") and item_type == "Series":
        with _jf_index_lock:
            _jf_index["by_tvdb"][str(providers["Tvdb"])] = item["Id"]

    ep_label = None
    if is_episode:
        s_num = item.get("ParentIndexNumber")
        e_num = item.get("IndexNumber")
        prefix = f"T{s_num}·E{e_num} " if s_num is not None and e_num is not None else ""
        ep_label = f"{prefix}{item.get('Name') or ''}".strip()

    return {
        "id": item["Id"],
        "series_id": item.get("SeriesId") if is_episode else (item["Id"] if item_type == "Series" else None),
        "type": item_type,
        "name": item.get("SeriesName") or item.get("Name"),
        "episode": ep_label,
        "season_num": item.get("ParentIndexNumber") if is_episode else None,
        "episode_num": item.get("IndexNumber") if is_episode else None,
        "year": item.get("ProductionYear"),
        "kind": kind,
        "overview": (item.get("Overview") or "")[:450],
        "rating": round(item["CommunityRating"], 1) if item.get("CommunityRating") else None,
        "genres": (item.get("Genres") or [])[:4],
        "runtime_min": runtime_min,
        "remaining_min": remaining_min,
        "played": bool(data.get("Played")),
        "unplayed_count": data.get("UnplayedItemCount") or 0,
        "progress": round(data.get("PlayedPercentage") or 0, 1),
        "position_ticks": pos_ticks,
        "image": _art_url("poster", art_id, p_tag),
        "backdrop": _art_url("thumb", item["Id"], tags.get("Primary")) if (is_episode and tags.get("Primary")) else _art_url("backdrop", art_id, b_tag or p_tag),
    }


# ── What each endpoint answers ───────────────────────────────────────────────────────────

def status(admin: bool) -> dict:
    apps = ["jellyfin", "radarr", "sonarr", "prowlarr", "qbittorrent"]
    disk = shutil.disk_usage(STORAGE) if STORAGE and os.path.isdir(STORAGE) else None

    def check_indexers():
        if not admin:
            return None
        try:
            return len(arr("prowlarr", "GET", "/indexer", timeout=2))
        except Exception:
            return None

    def check_queue(app):
        try:
            return len(arr_queue(app))
        except Exception:
            return 0

    with ThreadPoolExecutor(max_workers=8) as pool:
        up_futs = {a: pool.submit(up, a) for a in apps}
        idx_fut = pool.submit(check_indexers)
        q_futs = [pool.submit(check_queue, a) for a in ("radarr", "sonarr")]
        up_map = {a: f.result() for a, f in up_futs.items()}
        indexers = idx_fut.result()
        dl_count = sum(f.result() for f in q_futs)

    return {
        "admin": admin,
        "apps": {a: {"up": up_map[a], "path": f"{PREFIX}/{a}/{'web/' if a == 'jellyfin' else ''}" if admin else None} for a in apps},
        "indexers": indexers,
        "downloads_count": dl_count,
        "disk": {"total": disk.total, "free": disk.free} if disk else None,
        "discover": discover.public_config(),
        "quality": quality.public_config(),
    }


def _recently_deleted() -> set[str]:
    now = time.time()
    with _deleted_lock:
        stale = [k for k, ts in _deleted_ids.items() if now - ts > 180]
        for k in stale:
            _deleted_ids.pop(k, None)
        return set(_deleted_ids.keys())


def _is_deleted(item: dict, deleted: set[str]) -> bool:
    if not deleted:
        return False
    return item.get("id") in deleted or item.get("series_id") in deleted


def home(who: dict) -> dict:
    cache_name = f"home_{who['id']}"
    try:
        uid = jellyfin.user_id(who)
        sid = jellyfin.server_id()
        fields = "Fields=Overview,Genres,ProviderIds,DateCreated,MediaSources&EnableImageTypes=Primary,Backdrop,Thumb"
        resume = jellyfin.api_call("GET", f"/UserItems/Resume?userId={uid}&limit=12&mediaTypes=Video&{fields}").get("Items", [])
        movies = jellyfin.api_call("GET", f"/Items/Latest?userId={uid}&limit=20&includeItemTypes=Movie&{fields}") or []
        series = jellyfin.api_call("GET", f"/Items/Latest?userId={uid}&limit=20&includeItemTypes=Series&{fields}") or []
        deleted = _recently_deleted()
        sources, warm = {}, []
        payload = {
            "resume": [c for i in resume if not _is_deleted((c := card(i, sources, warm)), deleted)],
            "movies": [c for i in movies if not _is_deleted((c := card(i, sources, warm)), deleted)],
            "series": [c for i in series if not _is_deleted((c := card(i, sources, warm)), deleted)],
            "server_id": sid,
            "stale": False,
        }
        _remember_art_sources(sources)
        _schedule_art_warm(warm)
        _write_catalog_cache(cache_name, payload)
        return payload
    except Exception as e:
        cached = _read_catalog_cache(cache_name)
        if cached:
            log(f"home fallback to disk cache: {e}")
            cached["stale"] = True
            return cached
        raise


def full_library(who: dict, kind: str) -> dict:
    if kind not in ("movie", "series"):
        raise ValueError("kind must be movie or series")
    cache_name = f"library_{who['id']}_{kind}"
    jf_type = "Movie" if kind == "movie" else "Series"
    try:
        uid = jellyfin.user_id(who)
        sid = jellyfin.server_id()
        fields = "Fields=Overview,Genres,ProviderIds,DateCreated&EnableImageTypes=Primary,Backdrop"
        res = jellyfin.api_call(
            "GET",
            f"/Items?userId={uid}&Recursive=true&IncludeItemTypes={jf_type}&SortBy=DateCreated,SortName&SortOrder=Descending&Limit=500&{fields}",
        )
        items = res.get("Items", [])
        deleted = _recently_deleted()
        sources, warm = {}, []
        payload = {
            "kind": kind,
            "items": [c for i in items if not _is_deleted((c := card(i, sources, warm)), deleted)],
            "server_id": sid,
            "stale": False,
        }
        _remember_art_sources(sources)
        _schedule_art_warm(warm)
        _write_catalog_cache(cache_name, payload)
        return payload
    except Exception as e:
        cached = _read_catalog_cache(cache_name)
        if cached:
            log(f"library({kind}) fallback to disk cache: {e}")
            cached["stale"] = True
            return cached
        raise


def _path_size_bytes(target_path: str | None, lib_root: str, is_movie: bool) -> int | None:
    """Measures exact disk usage in bytes for a movie folder/file or series folder inside lib_root."""
    if not target_path or not lib_root:
        return None
    try:
        root = os.path.realpath(lib_root)
        real = os.path.realpath(target_path)
        if not real.startswith(root + os.sep):
            return None
        scan = real
        if is_movie and os.path.isfile(real):
            parent = os.path.dirname(real)
            if parent != root and parent.startswith(root + os.sep):
                scan = parent
        if os.path.isfile(scan):
            return os.path.getsize(scan)
        if os.path.isdir(scan):
            total = 0
            for base_dir, _, files in os.walk(scan):
                for fn in files:
                    try:
                        total += os.path.getsize(os.path.join(base_dir, fn))
                    except OSError:
                        pass
            return total if total > 0 else None
    except OSError:
        return None
    return None


def item_detail(who: dict, item_id: str) -> dict:
    if not SAFE_ID_RE.match(item_id):
        raise ValueError("Invalid item id")
    uid = jellyfin.user_id(who)
    fields = "Fields=Overview,Genres,People,ProviderIds,MediaSources,MediaStreams,Path&EnableImageTypes=Primary,Backdrop,Thumb"
    it = jellyfin.api_call("GET", f"/Users/{uid}/Items/{item_id}?{fields}")
    sources, warm = {}, []
    out = card(it, sources, warm)
    out["overview"] = it.get("Overview") or ""
    out["tagline"] = (it.get("Taglines") or [None])[0]
    out["cast"] = [p.get("Name") for p in (it.get("People") or []) if p.get("Type") == "Actor" and p.get("Name")][:6]

    if it.get("Type") == "Series":
        ep_res = jellyfin.api_call(
            "GET",
            f"/Shows/{item_id}/Episodes?userId={uid}&Fields=Overview,MediaSources&EnableImageTypes=Primary",
        )
        episodes = ep_res.get("Items", [])
        seasons_map: dict[int, dict] = {}
        first_unplayed = None
        in_progress = None
        ep_size_sum = 0
        for ep in episodes:
            s_num = ep.get("ParentIndexNumber")
            s_key = s_num if s_num is not None else 0
            s_name = ep.get("SeasonName") or (f"Temporada {s_key}" if s_key else "Especiales")
            entry = card(ep, sources, warm)
            entry["title"] = ep.get("Name") or f"Episodio {ep.get('IndexNumber') or ''}"
            ep_sources = ep.get("MediaSources") or []
            ep_size = ep_sources[0].get("Size") if ep_sources else None
            if ep_size:
                entry["size_bytes"] = int(ep_size)
                ep_size_sum += int(ep_size)
            seasons_map.setdefault(s_key, {"number": s_key, "name": s_name, "episodes": []})["episodes"].append(entry)
            if entry["progress"] > 0 and not entry["played"] and in_progress is None:
                in_progress = entry
            if not entry["played"] and first_unplayed is None and s_key > 0:
                first_unplayed = entry
        seasons = [seasons_map[k] for k in sorted(seasons_map, key=lambda n: (n == 0, n))]
        out["seasons"] = seasons
        out["episode_count"] = len(episodes)
        disk_size = _path_size_bytes(it.get("Path"), library("series"), False)
        out["size_bytes"] = disk_size or (ep_size_sum if ep_size_sum > 0 else None)
        fallback_ep = seasons[0]["episodes"][0] if seasons and seasons[0]["episodes"] else None
        out["next_up"] = in_progress or first_unplayed or fallback_ep
    else:
        media_sources = it.get("MediaSources") or []
        ms0 = media_sources[0] if media_sources else {}
        streams = ms0.get("MediaStreams", [])
        video = next((s for s in streams if s.get("Type") == "Video"), None)
        audios = [
            {"index": s.get("Index"), "label": s.get("DisplayTitle") or s.get("Language") or f"Audio {s.get('Index')}", "lang": s.get("Language")}
            for s in streams if s.get("Type") == "Audio"
        ]
        subs = [
            {"index": s.get("Index"), "label": s.get("DisplayTitle") or s.get("Language") or f"Sub {s.get('Index')}", "lang": s.get("Language")}
            for s in streams if s.get("Type") == "Subtitle"
        ]
        v_range = (video.get("VideoRangeType") or video.get("VideoRange") or "") if video else ""
        out["video"] = {
            "width": video.get("Width") if video else None,
            "height": video.get("Height") if video else None,
            "codec": video.get("Codec") if video else None,
            "range": v_range if v_range and v_range.upper() != "SDR" else None,
        } if video else None
        out["container"] = (ms0.get("Container") or "").upper() or None
        out["bitrate"] = ms0.get("Bitrate") or None
        disk_size = _path_size_bytes(it.get("Path") or ms0.get("Path"), library("movies"), True)
        out["size_bytes"] = disk_size or (int(ms0["Size"]) if ms0.get("Size") else None)
        out["audios"] = audios
        out["subtitles"] = subs

    try:
        out["archive_id"] = archive.id_of(it)
        rec = archive.get(str(who["id"]), out["archive_id"])
    except (KeyError, ValueError):  # an episode, or nothing to know it by
        rec = None
    out["my_rating"] = rec["rating"] if rec else None
    _remember_art_sources(sources)
    _schedule_art_warm(warm)
    return out


def set_played(who: dict, item_id: str, played: bool) -> dict:
    if not SAFE_ID_RE.match(item_id):
        raise ValueError("Invalid item id")
    uid = jellyfin.user_id(who)
    method = "POST" if played else "DELETE"
    jellyfin.api_call(method, f"/Users/{uid}/PlayedItems/{item_id}")
    it = _jf_item(uid, item_id)
    if it["Type"] in ("Movie", "Series"):
        archive.set_watched(str(who["id"]), archive.id_of(it), played)
        _archive_item(str(who["id"]), uid, it)
    return {"ok": True, "played": played}


# ── Archive ──────────────────────────────────────────────────────────────────────────────

def _jf_item(uid: str, item_id: str) -> dict:
    if not SAFE_ID_RE.match(item_id):
        raise ValueError("Invalid item id")
    return jellyfin.api_call("GET", f"/Users/{uid}/Items/{item_id}?Fields=Path,ProviderIds,MediaSources,Overview,Genres,OriginalTitle")


def _jf_art(kind: str, item_id: str) -> bytes | None:
    found = get_art(kind, item_id)
    return found[0] if found else None


def _archive_item(user: str, uid: str, it: dict, always: bool = False) -> dict | None:
    episodes = None
    if it["Type"] == "Series":
        episodes = jellyfin.api_call("GET", f"/Shows/{it['Id']}/Episodes?userId={uid}").get("Items", [])
    rec = archive.observe(user, uid, it, jellyfin.api_call, episodes, always=always)
    if rec:
        archive.keep_art(rec["id"], lambda kind: _jf_art(kind, it["Id"]))
    return rec


def _archive_unowned(user: str, kind: str, tmdb: int, tvdb: int) -> str:
    """Archives a title that was never in the library (seen somewhere else)."""
    id = archive.make_id(kind, tmdb or None, tvdb or None)
    if archive.get(user, id):
        return id
    if kind == "movie":
        raw = arr("radarr", "GET", f"/movie/lookup/tmdb?tmdbId={tmdb}")
    else:
        tvdb = tvdb or discover.resolve_tvdb_from_tmdb(tmdb) or 0
        found = arr("sonarr", "GET", f"/series/lookup?term=tvdb:{tvdb}") if tvdb else []
        raw = found[0] if found else None
    if not raw or not raw.get("title"):
        raise ValueError("Not found")
    if kind == "series":
        id = archive.make_id(kind, raw.get("tmdbId"), raw.get("tvdbId"))
    ratings = raw.get("ratings") or {}
    value = ratings.get("value") or (ratings.get("tmdb") or ratings.get("imdb") or {}).get("value")
    fields = {
        "kind": kind, "title": raw["title"], "original_title": raw.get("originalTitle"), "year": raw.get("year") or None,
        "overview": raw.get("overview"), "genres": (raw.get("genres") or [])[:6], "runtime_min": raw.get("runtime") or None,
        "public_rating": round(float(value), 1) if value else None,
        "tmdb": str(raw["tmdbId"]) if raw.get("tmdbId") else None, "tvdb": str(raw["tvdbId"]) if raw.get("tvdbId") else None,
        "imdb": raw.get("imdbId"),
    }
    archive.save(user, id, {k: v for k, v in fields.items() if v})
    urls = {i.get("coverType"): i.get("remoteUrl") or i.get("url") or "" for i in raw.get("images") or []}
    sizes = {"poster": ("poster", "w500"), "backdrop": ("fanart", "w1280")}

    def fetch(which: str) -> bytes | None:
        cover, size = sizes[which]
        return _fetch_remote_image(urls.get(cover, "").replace("image.tmdb.org/t/p/original/", f"image.tmdb.org/t/p/{size}/"))
    archive.keep_art(id, fetch)
    return id


def _with_ratings(who: dict, items: list[dict]) -> list[dict]:
    """Adds that person's own rating to search results and recommendations."""
    mine = {}
    for rec in archive.records(str(who["id"])):
        for source in ("tmdb", "tvdb"):
            if rec[source]:
                mine[rec["kind"], source, rec[source]] = rec["rating"]
    for i in items:
        i["my_rating"] = mine.get((i["kind"], "tmdb", str(i.get("tmdb_id"))), mine.get((i["kind"], "tvdb", str(i.get("tvdb_id")))))
    return items


def rate(who: dict, body: dict) -> dict:
    user, rating, done = str(who["id"]), body.get("rating"), False
    if body.get("item_id"):
        uid = jellyfin.user_id(who)
        it = _jf_item(uid, str(body["item_id"]))
        if it["Type"] not in ("Movie", "Series"):
            raise ValueError("Only movies and series are rated")
        id = _archive_item(user, uid, it, always=True)["id"]
        data, total = it.get("UserData") or {}, it.get("RunTimeTicks") or 0
        # Stopped in the credits and rated: finished, so it leaves «continue watching».
        done = bool(rating and it["Type"] == "Movie" and total and (data.get("PlaybackPositionTicks") or 0) > 0.8 * total)
    elif body.get("archive_id"):
        id = str(body["archive_id"])
    else:
        kind = "series" if body.get("kind") == "series" else "movie"
        id = _archive_unowned(user, kind, int(body.get("tmdb_id") or 0), int(body.get("tvdb_id") or 0))
    rec = archive.rate(user, id, rating)
    if done:
        jellyfin.api_call("POST", f"/Users/{uid}/PlayedItems/{it['Id']}")
        rec = archive.save(user, id, {"position_ticks": 0})
    return archive.card(rec)


def archived(who: dict, id: str) -> dict:
    rec = archive.get(str(who["id"]), id)
    if rec is None:
        raise ValueError("Not in the archive")
    out = archive.card(rec)
    out["state"] = "available" if rec["installed"] else None
    if not rec["installed"]:
        app, what, field = ("radarr", "movie", "tmdb") if rec["kind"] == "movie" else ("sonarr", "series", "tvdb")
        try:
            entry = next((e for e in arr(app, "GET", f"/{what}", timeout=8) if rec[field] and str(e.get(f"{field}Id")) == rec[field]), None)
            if entry:
                busy = {r.get(f"{what}Id") for r in arr_queue(app)}
                out["state"] = "downloading" if entry["id"] in busy else "requested"
        except Exception as e:
            log(f"archive: state of {id}: {e}")
    return out


def forget_archived(who: dict, id: str) -> dict:
    rec = archive.get(str(who["id"]), id)
    if rec and rec["installed"]:
        raise ValueError("It's still installed")
    archive.remove(str(who["id"]), id)
    return {"ok": True}


def _arr_entry(app: str, it: dict, path: str | None) -> dict | None:
    """Radarr's or Sonarr's entry for a library item: by id, by path, by title."""
    what, field, source = ("movie", "tmdbId", "Tmdb") if app == "radarr" else ("series", "tvdbId", "Tvdb")
    entries = arr(app, "GET", f"/{what}", timeout=15) or []
    wanted = (it.get("ProviderIds") or {}).get(source)
    real = os.path.realpath(path) if path else ""
    name, year = (it.get("Name") or "").strip().lower(), it.get("ProductionYear")

    def holds(e: dict) -> bool:
        folder = os.path.realpath(e["path"]) if e.get("path") else ""
        return bool(real and folder) and (real == folder or real.startswith(folder + os.sep))
    for test in (lambda e: wanted and str(e.get(field)) == str(wanted), holds,
                 lambda e: (e.get("title") or "").strip().lower() == name and (not year or e.get("year") == year)):
        found = next((e for e in entries if test(e)), None)
        if found:
            return found
    return None


def uninstall_item(who: dict, item_id: str) -> dict:
    """Takes a movie or series off the disk, download included, after writing down what everyone
    had of it. If anything can't be asked or written, nothing is deleted."""
    with uninstall.lock:
        uid = jellyfin.user_id(who)
        it = _jf_item(uid, item_id)
        if it.get("Type") not in ("Movie", "Series"):
            raise ValueError("Only movies and series can be uninstalled")
        is_movie = it["Type"] == "Movie"
        for s in jellyfin.api_call("GET", "/Sessions") or []:
            now = s.get("NowPlayingItem") or {}
            if item_id in (now.get("Id"), now.get("SeriesId")):
                raise ValueError("playing_now")

        users = {**{k: v["jf_id"] for k, v in jellyfin.load().items()}, str(who["id"]): uid}
        kept = None
        for user, jf_uid in users.items():
            rec = _archive_item(user, jf_uid, it if jf_uid == uid else _jf_item(jf_uid, item_id), always=jf_uid == uid)
            if jf_uid == uid:
                kept = rec and archive.get(user, rec["id"])
        if not kept or kept["jf_id"] != item_id:
            raise OSError("the archive didn't keep the record: nothing was deleted")
        archive.keep_art(kept["id"], lambda kind: _jf_art(kind, item_id), force=True)

        root = library("movies" if is_movie else "series")
        path = it.get("Path") or ((it.get("MediaSources") or [{}])[0].get("Path"))
        target = path
        if is_movie and path and os.path.isfile(path) and os.path.realpath(os.path.dirname(path)) != os.path.realpath(root):
            target = os.path.dirname(path)
        app = "radarr" if is_movie else "sonarr"
        done = uninstall.run(arr, app, _arr_entry(app, it, path), target, root)

        with _deleted_lock:
            _deleted_ids[item_id] = time.time()
        for user in users:
            archive.mark_uninstalled(user, kept["id"])
        for call in (("DELETE", f"/Items/{item_id}"),
                     ("POST", "/Library/Media/Updated", {"Updates": [{"Path": path, "UpdateType": "Deleted"}]}),
                     ("POST", "/Library/Refresh")):
            try:
                jellyfin.api_call(*call)
            except Exception:
                pass

        providers = it.get("ProviderIds") or {}
        with _jf_index_lock:
            _jf_index["by_tmdb"].pop(str(providers.get("Tmdb")), None)
            _jf_index["by_tvdb"].pop(str(providers.get("Tvdb")), None)
        with _arr_art_lock:
            _arr_art["at"] = 0.0
        for kind in ("poster", "backdrop", "thumb"):
            try:
                os.remove(_art_path(kind, item_id))
            except OSError:
                pass
        shutil.rmtree(CATALOG_CACHE, ignore_errors=True)
        log(f"uninstalled {it.get('Name')!r}: {done}")
        return {"ok": True, "name": it.get("Name"), "archive_id": kept["id"], **done}


def search(q: str) -> list:
    q = q.strip()[:100]
    if len(q) < 2:
        return []
    out = []
    downloading = {r.get("movieId") for r in arr_queue("radarr")} | {("s", r.get("seriesId")) for r in arr_queue("sonarr")}
    term = urllib.parse.quote(q)
    with _jf_index_lock:
        jf_tmdb = dict(_jf_index["by_tmdb"])
        jf_tvdb = dict(_jf_index["by_tvdb"])
    for m in arr("radarr", "GET", f"/movie/lookup?term={term}")[:14]:
        state = "downloading" if m.get("id") in downloading else "available" if m.get("hasFile") else "requested" if m.get("id") else None
        tmdb = m.get("tmdbId")
        ratings = m.get("ratings") or {}
        val = (ratings.get("tmdb") or ratings.get("imdb") or {}).get("value")
        out.append({
            "kind": "movie",
            "id": tmdb,
            "tmdb_id": tmdb,
            "imdb_id": m.get("imdbId"),
            "jellyfin_id": jf_tmdb.get(str(tmdb)) if tmdb and state == "available" else None,
            "title": m.get("title"),
            "original_title": m.get("originalTitle") or m.get("title"),
            "year": m.get("year"),
            "rating": round(float(val), 1) if val else None,
            "overview": (m.get("overview") or "")[:400],
            "poster": poster(m),
            "state": state,
            "runtime": m.get("runtime"),
        })
    for s in arr("sonarr", "GET", f"/series/lookup?term={term}")[:14]:
        stats = s.get("statistics") or {}
        have = s.get("id") and stats.get("episodeFileCount")
        state = "downloading" if ("s", s.get("id")) in downloading else "available" if have else "requested" if s.get("id") else None
        tvdb = s.get("tvdbId")
        val = (s.get("ratings") or {}).get("value")
        out.append({
            "kind": "series",
            "id": tvdb,
            "tvdb_id": tvdb,
            "tmdb_id": s.get("tmdbId") or None,
            "imdb_id": s.get("imdbId"),
            "jellyfin_id": jf_tvdb.get(str(tvdb)) if tvdb and state == "available" else None,
            "title": s.get("title"),
            "original_title": s.get("title"),
            "year": s.get("year"),
            "rating": round(float(val), 1) if val else None,
            "overview": (s.get("overview") or "")[:400],
            "poster": poster(s),
            "state": state,
            "seasons": len([x for x in s.get("seasons", []) if x.get("seasonNumber")]),
        })
    lower = q.lower()
    out.sort(key=lambda r: 0 if (r["title"] or "").lower() == lower else 1)
    return [r for r in out if r["id"]]


def ask_for(kind: str, ident: int, tmdb_id: int | None = None, title: str = "", year: int | None = None) -> dict:
    if kind == "movie":
        tid = int(ident or tmdb_id or 0)
        if not tid:
            raise ValueError("Missing movie id")
        found = arr("radarr", "GET", f"/movie/lookup/tmdb?tmdbId={tid}")
        if found.get("id"):
            return {"state": "requested", "title": found["title"]}
        found.update(qualityProfileId=profile_id("radarr"), rootFolderPath=library("movies"), monitored=True,
                     minimumAvailability="released", addOptions={"searchForMovie": True})
        added = arr("radarr", "POST", "/movie", found)
        return {"state": "requested", "title": added["title"]}
    if kind == "series":
        tvdb = int(ident or 0)
        if not tvdb and tmdb_id:
            tvdb = discover.resolve_tvdb_from_tmdb(int(tmdb_id)) or 0
        results = arr("sonarr", "GET", f"/series/lookup?term=tvdb:{tvdb}") if tvdb else []
        if not results and title:
            results = arr("sonarr", "GET", f"/series/lookup?term={urllib.parse.quote(title)}") or []
            if tmdb_id:
                results = [r for r in results if r.get("tmdbId") == int(tmdb_id)] or results
            if year:
                results = [r for r in results if r.get("year") == int(year)] or results
        if not results:
            raise ValueError("Not found in Sonarr")
        found = results[0]
        if found.get("id"):
            return {"state": "requested", "title": found["title"]}
        found.update(qualityProfileId=profile_id("sonarr"), rootFolderPath=library("series"), monitored=True, seasonFolder=True,
                     addOptions={"searchForMissingEpisodes": True, "monitor": "all"})
        added = arr("sonarr", "POST", "/series", found)
        return {"state": "requested", "title": added["title"]}
    raise ValueError("kind is movie or series")


def downloads() -> list:
    out = []
    for app, kind in (("radarr", "movie"), ("sonarr", "series")):
        try:
            records = arr_queue(app)
        except Exception:
            continue
        for r in records:
            size, left = r.get("size") or 0, r.get("sizeleft") or 0
            title = (r.get("movie") or {}).get("title") or (r.get("series") or {}).get("title") or r.get("title")
            episode = r.get("episode") or {}
            out.append({
                "kind": kind,
                "title": title,
                "detail": f"T{episode['seasonNumber']}·E{episode['episodeNumber']} {episode.get('title') or ''}".strip() if episode.get("seasonNumber") is not None else r.get("title"),
                "progress": round(100 * (size - left) / size, 1) if size else 0,
                "size": size,
                "eta": r.get("timeleft"),
                "state": r.get("trackedDownloadState") or r.get("status"),
                "problem": "; ".join(m for s in r.get("statusMessages") or [] for m in s.get("messages") or []) or r.get("errorMessage"),
            })
    return out


def image(url: str) -> tuple[bytes, str]:
    if (urllib.parse.urlsplit(url).hostname or "") not in IMAGE_HOSTS or not url.startswith("https://"):
        raise PermissionError(url)
    os.makedirs(IMAGE_CACHE, exist_ok=True)
    path = os.path.join(IMAGE_CACHE, hashlib.sha256(url.encode()).hexdigest())
    if os.path.exists(path):
        with open(path, "rb") as f:
            data = f.read()
        return data, _sniff_image_type(data)
    req = urllib.request.Request(url, headers={"User-Agent": "TPMedia"})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = r.read(5 * 1024 * 1024)
        kind = r.headers.get("Content-Type", "image/jpeg")
    if not kind.startswith("image/"):
        raise PermissionError(url)
    tmp = f"{path}.{threading.get_ident()}.tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    return data, kind


# ── HTTP ─────────────────────────────────────────────────────────────────────────────────

class Handler(BaseHTTPRequestHandler):
    def send(self, status: int, body, kind: str = "application/json", cache: str = "no-store") -> None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", cache)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def who(self) -> tuple[dict | None, bool]:
        user_id = self.headers.get("X-TPCloud-User-Id")
        if not user_id:
            return None, False
        return account(user_id), self.headers.get("X-TPCloud-Admin") == "1"

    def body(self) -> dict:
        length = min(int(self.headers.get("Content-Length") or 0), 64 * 1024)
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return {}

    def route(self, method: str) -> None:
        url = urllib.parse.urlsplit(self.path)
        query = dict(urllib.parse.parse_qsl(url.query))
        who, admin = self.who()
        if who is None:
            return self.send(401, {"detail": "Not signed in"})
        path = url.path
        try:
            if method == "GET" and path == "/api/status":
                return self.send(200, status(admin))
            if method == "GET" and path == "/api/home":
                return self.send(200, home(who))
            if method == "GET" and path == "/api/library":
                return self.send(200, full_library(who, query.get("kind", "movie")))
            if method == "GET" and path.startswith("/api/item/"):
                item_id = path[len("/api/item/"):]
                return self.send(200, item_detail(who, item_id))
            if method == "DELETE" and path.startswith("/api/item/"):
                if not admin:
                    raise PermissionError("Admin only")
                item_id = path[len("/api/item/"):]
                return self.send(200, uninstall_item(who, item_id))
            if method == "POST" and path.startswith("/api/item/") and path.endswith("/played"):
                item_id = path[len("/api/item/"):-len("/played")]
                return self.send(200, set_played(who, item_id, bool(self.body().get("played"))))
            if method == "GET" and path == "/api/archive":
                return self.send(200, {"items": archive.cards(str(who["id"]))})
            if method == "GET" and path.startswith("/api/archive/art/"):
                kind, _, ident = path[len("/api/archive/art/"):].partition("/")
                data = archive.art(kind, ident)
                if not data:
                    return self.send(404, {"detail": "No artwork"})
                return self.send(200, data, _sniff_image_type(data), "private, max-age=86400")
            if path.startswith("/api/archive/") and method in ("GET", "DELETE"):
                return self.send(200, (archived if method == "GET" else forget_archived)(who, path[len("/api/archive/"):]))
            if method == "POST" and path == "/api/rate":
                return self.send(200, rate(who, self.body()))
            if method == "GET" and path.startswith("/api/art/"):
                parts = path[len("/api/art/"):].split("/")
                if len(parts) != 2:
                    return self.send(404, {"detail": "Not found"})
                result = get_art(parts[0], parts[1])
                if not result:
                    return self.send(404, {"detail": "No artwork"})
                data, kind = result
                cache = "public, max-age=2592000, immutable" if query.get("v") else "public, max-age=86400"
                return self.send(200, data, kind, cache)
            if method == "GET" and path == "/api/search":
                return self.send(200, {"results": _with_ratings(who, search(query.get("q", "")))})
            if method == "GET" and path == "/api/discover":
                uid = None
                try:
                    uid = jellyfin.user_id(who)
                except Exception:
                    pass
                with _jf_index_lock:
                    idx_snap = {"by_tmdb": dict(_jf_index["by_tmdb"]), "by_tvdb": dict(_jf_index["by_tvdb"])}
                found = discover.discover(
                    arr,
                    jellyfin.api_call,
                    uid,
                    idx_snap,
                    mode=query.get("mode") or discover.get_config()["default_mode"],
                    kind=query.get("kind", "movie"),
                    genre=query.get("genre", ""),
                    min_rating=float(query.get("min_rating") or 0),
                    decade=query.get("decade", ""),
                    page=int(query.get("page") or 1),
                )
                for group in (found, *found["shelves"]):
                    _with_ratings(who, group["items"])
                return self.send(200, found)
            if method == "GET" and path == "/api/discover/availability":
                kind = "series" if query.get("kind") == "series" else "movie"
                tmdb_id = int(query["tmdb"]) if (query.get("tmdb") or "").isdigit() else None
                tvdb_id = int(query["tvdb"]) if (query.get("tvdb") or "").isdigit() else None
                year = int(query["year"]) if (query.get("year") or "").isdigit() else None
                title = (query.get("title") or "")[:120]
                imdb_id = query.get("imdb") or None
                force = query.get("force") == "1"
                idx = discover.check_prowlarr(arr, kind=kind, title=title, year=year, tmdb_id=tmdb_id, tvdb_id=tvdb_id, imdb_id=imdb_id, force=force)
                prov = discover.watch_providers(kind, tmdb_id)
                return self.send(200, {"indexer": idx, "providers": prov})
            if method == "GET" and path == "/api/discover/pick":
                uid = None
                try:
                    uid = jellyfin.user_id(who)
                except Exception:
                    pass
                with _jf_index_lock:
                    idx_snap = {"by_tmdb": dict(_jf_index["by_tmdb"]), "by_tvdb": dict(_jf_index["by_tvdb"])}
                pick = discover.surprise_pick(
                    arr,
                    jellyfin.api_call,
                    uid,
                    idx_snap,
                    mode=query.get("mode") or discover.get_config()["default_mode"],
                    kind=query.get("kind", "movie"),
                    genre=query.get("genre", ""),
                    min_rating=float(query.get("min_rating") or 7.0),
                    decade=query.get("decade", ""),
                )
                return self.send(200, {"item": pick and _with_ratings(who, [pick])[0]})
            if method == "GET" and path == "/api/discover/settings":
                return self.send(200, discover.public_config())
            if method == "POST" and path == "/api/discover/settings":
                if not admin:
                    raise PermissionError("Admin only")
                return self.send(200, discover.save_config(self.body()))
            if method == "POST" and path == "/api/quality":
                if not admin:
                    raise PermissionError("Admin only")
                return self.send(200, quality.save_config(self.body()))
            if method == "POST" and path == "/api/request":
                b = self.body()
                return self.send(200, ask_for(
                    b.get("kind", ""),
                    int(b.get("id") or 0),
                    tmdb_id=int(b["tmdb_id"]) if b.get("tmdb_id") else None,
                    title=str(b.get("title") or ""),
                    year=int(b["year"]) if b.get("year") else None,
                ))
            if method == "GET" and path == "/api/downloads":
                return self.send(200, {"downloads": downloads()})
            if method == "GET" and path == "/api/image":
                data, kind = image(query.get("u", ""))
                return self.send(200, data, kind, "public, max-age=604800")
            if method == "GET" and path == "/api/jellyfin/session":
                return self.send(200, jellyfin.session(who, query.get("device")))
            if method == "POST" and path == "/api/jellyfin/quickconnect":
                jellyfin.quick_connect(who, str(self.body().get("code", "")))
                return self.send(200, {"ok": True})
            if method == "GET" and path == "/api/jellyfin/credentials":
                entry = jellyfin.ensure(who)
                return self.send(200, {"username": entry["name"], "password": entry["password"], "path": f"{PREFIX}/jellyfin"})
            return self.send(404, {"detail": "Not found"})
        except PermissionError:
            return self.send(403, {"detail": "Not allowed"})
        except ValueError as e:
            return self.send(400, {"detail": str(e)})
        except HTTPError as e:
            log(f"{method} {path}: {e}")
            if path == "/api/jellyfin/quickconnect":
                return self.send(400, {"detail": "That code isn't valid (or it expired)"})
            return self.send(502, {"detail": "One of the apps said no"})
        except OSError as e:
            log(f"{method} {path}: {e}")
            return self.send(503, {"detail": "One of the apps isn't answering yet"})

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def do_DELETE(self):
        self.route("DELETE")

    def log_message(self, fmt, *args):
        if "/api/image" not in self.path and "/api/art/" not in self.path:
            log(fmt % args)


def remuxed(kind: str, old: str, new: str) -> None:
    """A Blu-ray stream became an MKV: Radarr or Sonarr and Jellyfin take the new file."""
    app, items, command, ident = (("radarr", "/movie", "RescanMovie", "movieId") if kind == "movies"
                                  else ("sonarr", "/series", "RescanSeries", "seriesId"))
    try:
        for item in arr(app, "GET", items):
            if new.startswith(item["path"].rstrip("/") + "/"):
                arr(app, "POST", "/command", {"name": command, ident: item["id"]})
    except Exception as e:
        log(f"remux: {app} didn't take {new}: {e}")
    try:
        jellyfin.api_call("POST", "/Library/Media/Updated", {"Updates": [
            {"Path": old, "UpdateType": "Deleted"}, {"Path": new, "UpdateType": "Created"}]})
    except Exception as e:
        log(f"remux: jellyfin didn't take {new}: {e}")


def subtitled(video: str) -> None:
    """A film or an episode got its .en.srt: Jellyfin looks at it again."""
    try:
        jellyfin.api_call("POST", "/Library/Media/Updated", {"Updates": [{"Path": video, "UpdateType": "Modified"}]})
    except Exception as e:
        log(f"subtitles: jellyfin didn't take {video}: {e}")


if __name__ == "__main__":
    threading.Thread(target=_art_warmer_loop, daemon=True).start()
    jellyfin.sync_forever(accounts)
    remux.forever(remuxed)
    subtitles.forever(subtitled)
    archive.sync_forever(lambda: [(k, v["jf_id"]) for k, v in jellyfin.load().items()], jellyfin.api_call, _jf_art, _recently_deleted)
    log(f"media api on 127.0.0.1:{port('api')}")
    ThreadingHTTPServer(("127.0.0.1", port("api")), Handler).serve_forever()
