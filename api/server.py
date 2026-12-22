"""Media's own API, behind TPCloud's sign-in at /media/api: what the Media page reads and does. The
gateway says who's asking (X-TPCloud-User-Id, X-TPCloud-Admin); the apps are on 127.0.0.1.

GET  /api/status                 the apps, the disk, the links admins get
GET  /api/home                   that person's «continue watching» and the newest in the library
GET  /api/search?q=              films (Radarr) and series (Sonarr) to ask for, and whether they're there
POST /api/request                {kind: movie|series, id}: ask for one (added and searched for)
GET  /api/downloads              what's downloading now
GET  /api/image?u=               posters from TMDB/TheTVDB, through here (TPCloud's pages load only their own)
GET  /api/jellyfin/session       a Jellyfin session for the web player, as that person
POST /api/jellyfin/quickconnect  {code}: approve a phone or TV
GET  /api/jellyfin/credentials   that person's Jellyfin user and password (for Infuse)
"""

import hashlib
import json
import os
import shutil
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import jellyfin  # noqa: E402
from common import DATA, PREFIX, STORAGE, HTTPError, accounts, api_key, base, library, log, port, request, secrets  # noqa: E402

KEYS = {k: api_key(v) for k, v in secrets().items()}
IMAGE_HOSTS = {"image.tmdb.org", "artworks.thetvdb.com", "assets.fanart.tv"}
IMAGE_CACHE = os.path.join(DATA, "cache", "images")
_accounts = {"at": 0.0, "list": []}
_accounts_lock = threading.Lock()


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
    """HD-1080p when there is one: what most screens play without the server re-encoding it."""
    profiles = arr(app, "GET", "/qualityprofile")
    for name in ("HD-1080p", "HD - 720p/1080p", "HD-720p"):
        found = next((p["id"] for p in profiles if p["name"] == name), None)
        if found:
            return found
    return profiles[0]["id"]


def queue(app: str) -> list:
    return arr(app, "GET", "/queue?pageSize=100&includeUnknownMovieItems=false" if app == "radarr" else "/queue?pageSize=100").get("records", [])


# ── What each endpoint answers ───────────────────────────────────────────────────────────

def status(admin: bool) -> dict:
    apps = ["jellyfin", "radarr", "sonarr", "prowlarr", "qbittorrent"]
    disk = shutil.disk_usage(STORAGE) if STORAGE and os.path.isdir(STORAGE) else None
    indexers = None
    if admin:
        try:
            indexers = len(arr("prowlarr", "GET", "/indexer"))
        except Exception:
            pass
    return {
        "admin": admin,
        "apps": {a: {"up": up(a), "path": f"{PREFIX}/{a}/" if admin else None} for a in apps},
        "player": f"{PREFIX}/jellyfin/web/",
        "indexers": indexers,
        "disk": {"total": disk.total, "free": disk.free} if disk else None,
    }


def card(item: dict) -> dict:
    kind = "series" if item.get("Type") in ("Series", "Episode", "Season") else "movie"
    image_id = item.get("SeriesId") if item.get("Type") == "Episode" and item.get("SeriesId") else item["Id"]
    data = item.get("UserData") or {}
    return {
        "id": item["Id"],
        "name": item.get("SeriesName") or item.get("Name"),
        "episode": item.get("Name") if item.get("Type") == "Episode" else None,
        "year": item.get("ProductionYear"),
        "kind": kind,
        "progress": round(data.get("PlayedPercentage") or 0, 1),
        "image": f"{PREFIX}/jellyfin/Items/{image_id}/Images/Primary?maxHeight=420&quality=90",
        "backdrop": f"{PREFIX}/jellyfin/Items/{image_id}/Images/Backdrop?maxWidth=1280&quality=85",
    }


def home(who: dict) -> dict:
    me = jellyfin.session(who)
    tok, uid = me["token"], me["user_id"]
    fields = "fields=PrimaryImageAspectRatio,ProductionYear&enableImageTypes=Primary,Backdrop"
    resume = jellyfin.call("GET", f"/UserItems/Resume?userId={uid}&limit=12&mediaTypes=Video&{fields}", token=tok).get("Items", [])
    movies = jellyfin.call("GET", f"/Items/Latest?userId={uid}&limit=18&includeItemTypes=Movie&{fields}", token=tok)
    series = jellyfin.call("GET", f"/Items/Latest?userId={uid}&limit=18&includeItemTypes=Series&{fields}", token=tok)
    return {"resume": [card(i) for i in resume], "movies": [card(i) for i in movies], "series": [card(i) for i in series], "server_id": me["server_id"]}


def search(q: str) -> list:
    q = q.strip()[:100]
    if len(q) < 2:
        return []
    out = []
    downloading = {r.get("movieId") for r in queue("radarr")} | {("s", r.get("seriesId")) for r in queue("sonarr")}
    term = urllib.parse.quote(q)
    for m in arr("radarr", "GET", f"/movie/lookup?term={term}")[:12]:
        state = "downloading" if m.get("id") in downloading else "available" if m.get("hasFile") else "requested" if m.get("id") else None
        out.append({"kind": "movie", "id": m.get("tmdbId"), "title": m.get("title"), "year": m.get("year"), "overview": (m.get("overview") or "")[:400],
                    "poster": poster(m), "state": state, "runtime": m.get("runtime")})
    for s in arr("sonarr", "GET", f"/series/lookup?term={term}")[:12]:
        stats = s.get("statistics") or {}
        have = s.get("id") and stats.get("episodeFileCount")
        state = "downloading" if ("s", s.get("id")) in downloading else "available" if have else "requested" if s.get("id") else None
        out.append({"kind": "series", "id": s.get("tvdbId"), "title": s.get("title"), "year": s.get("year"), "overview": (s.get("overview") or "")[:400],
                    "poster": poster(s), "state": state, "seasons": len([x for x in s.get("seasons", []) if x.get("seasonNumber")])})
    # Exact title matches first, then the rest as each app ranked them.
    lower = q.lower()
    out.sort(key=lambda r: 0 if (r["title"] or "").lower() == lower else 1)
    return [r for r in out if r["id"]]


def ask_for(kind: str, ident: int) -> dict:
    if kind == "movie":
        found = arr("radarr", "GET", f"/movie/lookup/tmdb?tmdbId={int(ident)}")
        if found.get("id"):
            return {"state": "requested", "title": found["title"]}
        found.update(qualityProfileId=profile_id("radarr"), rootFolderPath=library("movies"), monitored=True,
                     minimumAvailability="released", addOptions={"searchForMovie": True})
        added = arr("radarr", "POST", "/movie", found)
        return {"state": "requested", "title": added["title"]}
    if kind == "series":
        results = arr("sonarr", "GET", f"/series/lookup?term=tvdb:{int(ident)}")
        if not results:
            raise ValueError("Not found")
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
            records = queue(app)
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
            return f.read(), "image/jpeg"
    req = urllib.request.Request(url, headers={"User-Agent": "TPCloud-Media"})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = r.read(5 * 1024 * 1024)
        kind = r.headers.get("Content-Type", "image/jpeg")
    if not kind.startswith("image/"):
        raise PermissionError(url)
    with open(path + ".tmp", "wb") as f:
        f.write(data)
    os.replace(path + ".tmp", path)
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
            if method == "GET" and path == "/api/search":
                return self.send(200, {"results": search(query.get("q", ""))})
            if method == "POST" and path == "/api/request":
                b = self.body()
                return self.send(200, ask_for(b.get("kind", ""), int(b.get("id") or 0)))
            if method == "GET" and path == "/api/downloads":
                return self.send(200, {"downloads": downloads()})
            if method == "GET" and path == "/api/image":
                data, kind = image(query.get("u", ""))
                return self.send(200, data, kind, "public, max-age=604800")
            if method == "GET" and path == "/api/jellyfin/session":
                return self.send(200, jellyfin.session(who))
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

    def log_message(self, fmt, *args):
        if "/api/image" not in self.path:
            log(fmt % args)


if __name__ == "__main__":
    jellyfin.sync_forever(accounts)
    log(f"media api on 127.0.0.1:{port('api')}")
    ThreadingHTTPServer(("127.0.0.1", port("api")), Handler).serve_forever()
