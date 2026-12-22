"""Discover & recommendations engine for TPCloud Media.

Combines:
- Optional TMDB API (v3 key or v4 bearer token, stored in <data>/state.json): full Netflix-style
  browse by genre/decade/rating, personalized "Because you watched…" from Jellyfin, and Spain (or
  chosen region) streaming watch providers (JustWatch data via TMDB).
- Zero-config fallback via Radarr's built-in Discover proxy (/api/v3/importlist/movie: Trending,
  Popular, Recommendations) so Discover works out of the box even without a TMDB key.
- Real Prowlarr indexer availability: recent live feed from configured indexers + gentle
  background/on-demand release checking cached on disk (12 h TTL) so indexers are never hammered.
"""

from __future__ import annotations

import hashlib
import json
import os
import queue as pyqueue
import random
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from common import DATA, PREFIX, log, read_state, request, write_state

DISCOVER_CACHE = os.path.join(DATA, "cache", "discover")
AVAIL_FILE = os.path.join(DATA, "cache", "availability.json")
AVAIL_TTL = 12 * 3600  # 12 hours per title
FEED_TTL = 30 * 60     # 30 minutes for Prowlarr recent feed
TMDB_TTL = 6 * 3600    # 6 hours for discover/trending lists
PROVIDERS_TTL = 24 * 3600

_state_lock = threading.RLock()
_avail_lock = threading.RLock()
_avail_cache: dict | None = None

_check_queue: pyqueue.Queue = pyqueue.Queue(maxsize=120)
_check_queued: set[str] = set()
_check_lock = threading.Lock()
_worker_started = False

# Curated genre catalogue (TMDB IDs + Radarr English names + ES/EN labels).
MOVIE_GENRES = [
    {"id": 28, "en": "Action", "es": "Acción", "radarr": "action"},
    {"id": 878, "en": "Sci-Fi", "es": "Ciencia ficción", "radarr": "science fiction"},
    {"id": 53, "en": "Thriller", "es": "Thriller", "radarr": "thriller"},
    {"id": 35, "en": "Comedy", "es": "Comedia", "radarr": "comedy"},
    {"id": 18, "en": "Drama", "es": "Drama", "radarr": "drama"},
    {"id": 27, "en": "Horror", "es": "Terror", "radarr": "horror"},
    {"id": 12, "en": "Adventure", "es": "Aventura", "radarr": "adventure"},
    {"id": 80, "en": "Crime", "es": "Crimen", "radarr": "crime"},
    {"id": 16, "en": "Animation", "es": "Animación", "radarr": "animation"},
    {"id": 14, "en": "Fantasy", "es": "Fantasía", "radarr": "fantasy"},
    {"id": 9648, "en": "Mystery", "es": "Misterio", "radarr": "mystery"},
    {"id": 10749, "en": "Romance", "es": "Romance", "radarr": "romance"},
    {"id": 99, "en": "Documentary", "es": "Documental", "radarr": "documentary"},
]

SERIES_GENRES = [
    {"id": 10759, "en": "Action & Adventure", "es": "Acción y aventura"},
    {"id": 10765, "en": "Sci-Fi & Fantasy", "es": "Sci-Fi y fantasía"},
    {"id": 18, "en": "Drama", "es": "Drama"},
    {"id": 35, "en": "Comedy", "es": "Comedia"},
    {"id": 80, "en": "Crime", "es": "Crimen"},
    {"id": 9648, "en": "Mystery", "es": "Misterio"},
    {"id": 16, "en": "Animation", "es": "Animación"},
    {"id": 99, "en": "Documentary", "es": "Documental"},
]

GENRE_BY_ID = {g["id"]: g for g in MOVIE_GENRES + SERIES_GENRES}

QUALITY_RE = re.compile(r"\b(2160p|4k|uhd|1080p|720p|480p)\b", re.I)
RELEASE_CLEAN_RE = re.compile(
    r"[\.\s_-]+(19\d{2}|20\d{2})\b.*$|\b(2160p|1080p|720p|480p|bluray|bdrip|web[-.]?dl|webrip|hdrip|dvdrip|x264|x265|h\.?264|h\.?265|hevc|remux|proper|repack|s\d{1,2}e?\d*)\b.*$",
    re.I,
)
YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")


# ── Settings ─────────────────────────────────────────────────────────────────────────────

def get_config() -> dict:
    with _state_lock:
        cfg = (read_state().get("discover") or {})
        return {
            "tmdb_key": (cfg.get("tmdb_key") or "").strip(),
            "region": (cfg.get("region") or "ES").upper()[:2],
            "default_mode": cfg.get("default_mode") if cfg.get("default_mode") in ("catalog", "indexers") else "catalog",
        }


def public_config() -> dict:
    cfg = get_config()
    return {
        "has_tmdb": bool(cfg["tmdb_key"]),
        "region": cfg["region"],
        "default_mode": cfg["default_mode"],
    }


def save_config(updates: dict) -> dict:
    with _state_lock:
        state = read_state()
        cfg = dict(state.get("discover") or {})
        if "tmdb_key" in updates and updates["tmdb_key"] is not None:
            key = str(updates["tmdb_key"]).strip()
            if len(key) > 512:
                raise ValueError("Invalid TMDB key")
            cfg["tmdb_key"] = key
        if "region" in updates and updates["region"]:
            reg = "".join(c for c in str(updates["region"]).upper() if c.isalpha())[:2]
            if len(reg) == 2:
                cfg["region"] = reg
        if "default_mode" in updates and updates["default_mode"] in ("catalog", "indexers"):
            cfg["default_mode"] = updates["default_mode"]
        state["discover"] = cfg
        write_state(state)
    return public_config()


# ── Disk JSON cache ──────────────────────────────────────────────────────────────────────

def _cache_read(key: str, ttl: float):
    path = os.path.join(DISCOVER_CACHE, f"{hashlib.sha256(key.encode()).hexdigest()}.json")
    try:
        st = os.stat(path)
        if time.time() - st.st_mtime > ttl:
            return None
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _cache_write(key: str, data) -> None:
    os.makedirs(DISCOVER_CACHE, exist_ok=True)
    path = os.path.join(DISCOVER_CACHE, f"{hashlib.sha256(key.encode()).hexdigest()}.json")
    tmp = f"{path}.{threading.get_ident()}.tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


# ── TMDB client (optional) ───────────────────────────────────────────────────────────────

def _proxy_img(url: str | None) -> str | None:
    if not url:
        return None
    return f"{PREFIX}/api/image?u={urllib.parse.quote(url, safe='')}"


def tmdb_poster(path: str | None, size: str = "w342") -> str | None:
    if not path:
        return None
    if path.startswith("https://"):
        return _proxy_img(path.replace("image.tmdb.org/t/p/original/", f"image.tmdb.org/t/p/{size}/"))
    return _proxy_img(f"https://image.tmdb.org/t/p/{size}{path}")


def tmdb_get(path: str, params: dict | None = None, ttl: float = TMDB_TTL):
    key = get_config()["tmdb_key"]
    if not key:
        return None
    q = dict(params or {})
    q.setdefault("language", "es-ES")
    cache_key = f"tmdb:{path}:{json.dumps(q, sort_keys=True)}"
    cached = _cache_read(cache_key, ttl)
    if cached is not None:
        return cached
    headers = {"Accept": "application/json", "User-Agent": "TPCloud-Media"}
    # Accept both TMDB v4 Bearer tokens (JWT) and v3 short API keys.
    if len(key) > 60 or key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {key}"
    else:
        q["api_key"] = key
    url = f"https://api.themoviedb.org/3{path}?{urllib.parse.urlencode(q)}"
    data = request("GET", url, headers=headers, timeout=12)
    if data is not None:
        _cache_write(cache_key, data)
    return data


def _tmdb_card(raw: dict, kind: str) -> dict | None:
    tid = raw.get("id")
    title = raw.get("title") or raw.get("name")
    if not tid or not title:
        return None
    date = raw.get("release_date") or raw.get("first_air_date") or ""
    year = int(date[:4]) if len(date) >= 4 and date[:4].isdigit() else None
    g_ids = raw.get("genre_ids") or [g["id"] for g in (raw.get("genres") or []) if g.get("id")]
    genres = [GENRE_BY_ID[g]["es"] for g in g_ids if g in GENRE_BY_ID][:3]
    rating = round(float(raw["vote_average"]), 1) if raw.get("vote_average") else None
    return {
        "kind": kind,
        "tmdb_id": tid,
        "tvdb_id": None,
        "imdb_id": None,
        "title": title,
        "original_title": raw.get("original_title") or raw.get("original_name") or title,
        "year": year,
        "rating": rating,
        "votes": raw.get("vote_count") or 0,
        "overview": (raw.get("overview") or "")[:450],
        "genres": genres,
        "genre_ids": g_ids,
        "poster": tmdb_poster(raw.get("poster_path"), "w342"),
        "backdrop": tmdb_poster(raw.get("backdrop_path"), "w780"),
    }


def _radarr_card(raw: dict) -> dict | None:
    tid = raw.get("tmdbId")
    title = raw.get("title")
    if not tid or not title:
        return None
    imgs = raw.get("images") or []
    p_obj = next((i for i in imgs if i.get("coverType") == "poster"), None)
    b_obj = next((i for i in imgs if i.get("coverType") == "fanart"), None)
    p_url = p_obj and (p_obj.get("remoteUrl") or p_obj.get("url"))
    b_url = b_obj and (b_obj.get("remoteUrl") or b_obj.get("url"))
    ratings = raw.get("ratings") or {}
    val = (ratings.get("tmdb") or ratings.get("imdb") or {}).get("value")
    r_genres = [str(g).lower() for g in (raw.get("genres") or [])]
    g_ids = [g["id"] for g in MOVIE_GENRES if g["radarr"] in r_genres]
    genres_es = [GENRE_BY_ID[gid]["es"] for gid in g_ids][:3] or (raw.get("genres") or [])[:3]
    return {
        "kind": "movie",
        "tmdb_id": tid,
        "tvdb_id": None,
        "imdb_id": raw.get("imdbId"),
        "title": title,
        "original_title": raw.get("originalTitle") or title,
        "year": raw.get("year") or None,
        "rating": round(float(val), 1) if val else None,
        "votes": (ratings.get("tmdb") or ratings.get("imdb") or {}).get("votes") or 0,
        "overview": (raw.get("overview") or "")[:450],
        "genres": genres_es,
        "genre_ids": g_ids,
        "runtime": raw.get("runtime") or None,
        "poster": tmdb_poster(p_url, "w342") if p_url and p_url.startswith("https://") else None,
        "backdrop": tmdb_poster(b_url, "w780") if b_url and b_url.startswith("https://") else None,
        "_rec": bool(raw.get("isRecommendation")),
        "_trend": bool(raw.get("isTrending")),
        "_pop": bool(raw.get("isPopular")),
    }


# ── Watch providers (Spain / chosen region via TMDB/JustWatch) ───────────────────────────

def watch_providers(kind: str, tmdb_id: int | None) -> dict:
    cfg = get_config()
    region = cfg["region"]
    if not cfg["tmdb_key"] or not tmdb_id:
        return {"region": region, "configured": bool(cfg["tmdb_key"]), "flatrate": [], "rent": [], "buy": [], "link": None}
    seg = "movie" if kind == "movie" else "tv"
    try:
        res = tmdb_get(f"/{seg}/{int(tmdb_id)}/watch/providers", params={}, ttl=PROVIDERS_TTL) or {}
    except Exception:
        return {"region": region, "configured": True, "flatrate": [], "rent": [], "buy": [], "link": None}
    reg = (res.get("results") or {}).get(region) or {}

    def fmt(key: str) -> list:
        seen = set()
        out = []
        for p in reg.get(key) or []:
            name = p.get("provider_name")
            if not name or name in seen:
                continue
            seen.add(name)
            out.append({
                "name": name,
                "logo": tmdb_poster(p.get("logo_path"), "w92"),
            })
        return out[:8]

    return {
        "region": region,
        "configured": True,
        "flatrate": fmt("flatrate"),
        "rent": fmt("rent"),
        "buy": fmt("buy"),
        "link": reg.get("link"),
    }


def resolve_tvdb_from_tmdb(tmdb_id: int) -> int | None:
    try:
        res = tmdb_get(f"/tv/{int(tmdb_id)}/external_ids", params={}, ttl=PROVIDERS_TTL)
        return int(res["tvdb_id"]) if res and res.get("tvdb_id") else None
    except Exception:
        return None


# ── Prowlarr availability cache + background worker ──────────────────────────────────────

def _load_avail() -> dict:
    global _avail_cache
    with _avail_lock:
        if _avail_cache is None:
            try:
                with open(AVAIL_FILE) as f:
                    _avail_cache = json.load(f)
            except (OSError, ValueError):
                _avail_cache = {}
        return _avail_cache


def _save_avail(key: str, entry: dict) -> None:
    with _avail_lock:
        cur = _load_avail()
        cur[key] = entry
        os.makedirs(os.path.dirname(AVAIL_FILE), exist_ok=True)
        tmp = f"{AVAIL_FILE}.{threading.get_ident()}.tmp"
        with open(tmp, "w") as f:
            json.dump(cur, f)
        os.replace(tmp, AVAIL_FILE)


def avail_key(kind: str, tmdb_id: int | None = None, tvdb_id: int | None = None, title: str = "", year: int | None = None) -> str:
    if tmdb_id:
        return f"{kind}:tmdb:{tmdb_id}"
    if tvdb_id:
        return f"{kind}:tvdb:{tvdb_id}"
    return f"{kind}:q:{title.strip().lower()}:{year or ''}"


def cached_avail(key: str) -> dict | None:
    entry = _load_avail().get(key)
    if not entry:
        return None
    if time.time() - entry.get("checked_at", 0) > AVAIL_TTL:
        return None
    return entry


def _rank_quality(title: str) -> tuple[int, str]:
    m = QUALITY_RE.search(title or "")
    if not m:
        return 0, ""
    q = m.group(1).lower()
    if q in ("2160p", "4k", "uhd"):
        return 4, "4K"
    if q == "1080p":
        return 3, "1080p"
    if q == "720p":
        return 2, "720p"
    return 1, "480p"


def check_prowlarr(arr_fn, kind: str, title: str, year: int | None = None, tmdb_id: int | None = None, tvdb_id: int | None = None, imdb_id: str | None = None, force: bool = False) -> dict:
    """Queries Prowlarr for releases of a title and caches the result on disk for 12 hours."""
    key = avail_key(kind, tmdb_id=tmdb_id, tvdb_id=tvdb_id, title=title, year=year)
    if not force:
        hit = cached_avail(key)
        if hit is not None:
            return hit

    try:
        indexers = arr_fn("prowlarr", "GET", "/indexer", timeout=6) or []
    except Exception:
        indexers = []
    if not indexers:
        return {"checked": True, "available": False, "no_indexers": True, "count": 0, "max_seeders": 0, "best_quality": "", "checked_at": int(time.time())}

    cats = "2000" if kind == "movie" else "5000"
    stype = "movie" if kind == "movie" else "tvsearch"
    q_str = f"{title} {year}".strip() if (kind == "movie" and year) else title.strip()
    if not q_str and imdb_id:
        q_str = imdb_id

    releases = []
    try:
        qs = urllib.parse.urlencode({"query": q_str, "type": stype, "categories": cats, "limit": 40})
        releases = arr_fn("prowlarr", "GET", f"/search?{qs}", timeout=18) or []
    except Exception as e:
        log(f"prowlarr availability check failed for {q_str!r}: {e}")
        return {"checked": False, "available": False, "count": 0, "max_seeders": 0, "best_quality": "", "checked_at": int(time.time())}

    # Keep healthy releases (seeders > 0 for torrents, or usenet where seeders is None).
    good = [r for r in releases if r.get("protocol") == "usenet" or (r.get("seeders") or 0) > 0]
    if not good and releases:
        # Some indexers report 0 seeders even when downloadable; fall back only if exact match exists.
        good = releases[:5]

    max_seeds = max((int(r.get("seeders") or 0) for r in good), default=0)
    best_rank, best_q = 0, ""
    idx_names = []
    for r in good:
        rank, qlabel = _rank_quality(r.get("title") or "")
        if rank > best_rank:
            best_rank, best_q = rank, qlabel
        name = r.get("indexer")
        if name and name not in idx_names:
            idx_names.append(name)

    entry = {
        "checked": True,
        "available": len(good) > 0,
        "count": len(good),
        "max_seeders": max_seeds,
        "best_quality": best_q,
        "indexers": idx_names[:4],
        "checked_at": int(time.time()),
    }
    _save_avail(key, entry)
    return entry


def start_availability_worker(arr_fn) -> None:
    global _worker_started
    if _worker_started:
        return
    _worker_started = True

    def loop():
        while True:
            job = _check_queue.get()
            try:
                check_prowlarr(
                    arr_fn,
                    kind=job["kind"],
                    title=job["title"],
                    year=job.get("year"),
                    tmdb_id=job.get("tmdb_id"),
                    tvdb_id=job.get("tvdb_id"),
                    imdb_id=job.get("imdb_id"),
                )
            except Exception:
                pass
            finally:
                _check_queue.task_done()
            # Gentle pacing so public/private indexers are never rate-limited.
            time.sleep(2.5)

    threading.Thread(target=loop, daemon=True).start()


def schedule_availability_checks(items: list[dict], limit: int = 8) -> None:
    added = 0
    for it in items:
        if added >= limit:
            break
        key = avail_key(it["kind"], tmdb_id=it.get("tmdb_id"), tvdb_id=it.get("tvdb_id"), title=it.get("title", ""), year=it.get("year"))
        if cached_avail(key) is not None:
            continue
        with _check_lock:
            if key in _check_queued:
                continue
            _check_queued.add(key)
        try:
            _check_queue.put_nowait({
                "kind": it["kind"],
                "title": it.get("original_title") or it.get("title") or "",
                "year": it.get("year"),
                "tmdb_id": it.get("tmdb_id"),
                "tvdb_id": it.get("tvdb_id"),
                "imdb_id": it.get("imdb_id"),
            })
            added += 1
        except pyqueue.Full:
            break


# ── Prowlarr live recent feed (100% available right now in user's indexers) ──────────────

def _clean_release_name(raw_title: str) -> tuple[str, int | None]:
    m_year = YEAR_RE.search(raw_title or "")
    year = int(m_year.group(1)) if m_year else None
    cleaned = RELEASE_CLEAN_RE.sub("", raw_title or "")
    cleaned = re.sub(r"[\._]+", " ", cleaned)
    cleaned = re.sub(r"\[[^\]]*\]|\([^\)]*\)", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -–:")
    return cleaned, year


def prowlarr_feed(arr_fn, kind: str) -> list[dict]:
    """Fetches recent/hot releases directly from configured Prowlarr indexers, deduplicates by
    title, enriches with Radarr/Sonarr/TMDB posters & ratings, and caches for 30 minutes."""
    cache_key = f"prowlarr_feed:{kind}"
    cached = _cache_read(cache_key, FEED_TTL)
    if cached is not None:
        return cached

    cats = "2000" if kind == "movie" else "5000"
    stype = "movie" if kind == "movie" else "tvsearch"
    try:
        releases = arr_fn("prowlarr", "GET", f"/search?type={stype}&categories={cats}&limit=100", timeout=20) or []
    except Exception as e:
        log(f"prowlarr feed({kind}) failed: {e}")
        return []

    # Group releases by tmdbId / imdbId / cleaned title
    grouped: dict[str, dict] = {}
    for r in releases:
        raw_t = r.get("title") or ""
        seeds = int(r.get("seeders") or 0)
        if r.get("protocol") != "usenet" and seeds <= 0:
            continue
        tmdb = r.get("tmdbId") or None
        tvdb = r.get("tvdbId") or None
        imdb = f"tt{int(r['imdbId']):07d}" if isinstance(r.get("imdbId"), int) and r["imdbId"] > 0 else (r.get("imdbId") if isinstance(r.get("imdbId"), str) and r["imdbId"].startswith("tt") else None)
        cleaned, year = _clean_release_name(raw_t)
        if not cleaned or len(cleaned) < 2:
            continue
        gkey = f"tmdb:{tmdb}" if tmdb else (f"tvdb:{tvdb}" if tvdb else f"{cleaned.lower()}:{year or ''}")
        rank, qlabel = _rank_quality(raw_t)
        cur = grouped.get(gkey)
        if not cur:
            grouped[gkey] = {
                "title": cleaned,
                "year": year,
                "tmdb_id": int(tmdb) if tmdb else None,
                "tvdb_id": int(tvdb) if tvdb else None,
                "imdb_id": imdb,
                "count": 1,
                "max_seeders": seeds,
                "best_rank": rank,
                "best_quality": qlabel,
                "indexers": [r["indexer"]] if r.get("indexer") else [],
            }
        else:
            cur["count"] += 1
            cur["max_seeders"] = max(cur["max_seeders"], seeds)
            if rank > cur["best_rank"]:
                cur["best_rank"], cur["best_quality"] = rank, qlabel
            if r.get("indexer") and r["indexer"] not in cur["indexers"]:
                cur["indexers"].append(r["indexer"])

    ranked = sorted(grouped.values(), key=lambda x: (x["max_seeders"], x["count"]), reverse=True)[:24]
    items = []
    seen_ids = set()
    has_tmdb = bool(get_config()["tmdb_key"])

    for g in ranked:
        card_item = None
        if has_tmdb and g["tmdb_id"]:
            try:
                seg = "movie" if kind == "movie" else "tv"
                raw = tmdb_get(f"/{seg}/{g['tmdb_id']}", ttl=PROVIDERS_TTL)
                card_item = raw and _tmdb_card(raw, kind)
            except Exception:
                pass
        if not card_item and has_tmdb:
            try:
                seg = "movie" if kind == "movie" else "tv"
                params = {"query": g["title"]}
                if g["year"]:
                    params["year" if kind == "movie" else "first_air_date_year"] = g["year"]
                found = (tmdb_get(f"/search/{seg}", params=params, ttl=PROVIDERS_TTL) or {}).get("results") or []
                if found:
                    card_item = _tmdb_card(found[0], kind)
            except Exception:
                pass
        if not card_item and kind == "movie":
            try:
                if g["tmdb_id"]:
                    raw = arr_fn("radarr", "GET", f"/movie/lookup/tmdb?tmdbId={g['tmdb_id']}", timeout=8)
                    card_item = raw and _radarr_card(raw)
                else:
                    found = arr_fn("radarr", "GET", f"/movie/lookup?term={urllib.parse.quote(g['title'])}", timeout=8) or []
                    pick = next((f for f in found if not g["year"] or f.get("year") == g["year"]), found[0] if found else None)
                    card_item = pick and _radarr_card(pick)
            except Exception:
                pass
        if not card_item and kind == "series":
            try:
                found = arr_fn("sonarr", "GET", f"/series/lookup?term={urllib.parse.quote(g['title'])}", timeout=8) or []
                pick = found[0] if found else None
                if pick:
                    imgs = pick.get("images") or []
                    p_obj = next((i for i in imgs if i.get("coverType") == "poster"), None)
                    p_url = p_obj and (p_obj.get("remoteUrl") or p_obj.get("url"))
                    card_item = {
                        "kind": "series",
                        "tmdb_id": pick.get("tmdbId") or None,
                        "tvdb_id": pick.get("tvdbId") or None,
                        "imdb_id": pick.get("imdbId"),
                        "title": pick.get("title") or g["title"],
                        "original_title": pick.get("title") or g["title"],
                        "year": pick.get("year") or g["year"],
                        "rating": round(float((pick.get("ratings") or {}).get("value") or 0), 1) or None,
                        "votes": (pick.get("ratings") or {}).get("votes") or 0,
                        "overview": (pick.get("overview") or "")[:450],
                        "genres": (pick.get("genres") or [])[:3],
                        "genre_ids": [],
                        "poster": _proxy_img(p_url) if p_url and p_url.startswith("https://") else None,
                        "backdrop": None,
                    }
            except Exception:
                pass

        if not card_item:
            continue
        dedup_key = card_item.get("tmdb_id") or card_item.get("tvdb_id") or card_item["title"].lower()
        if dedup_key in seen_ids:
            continue
        seen_ids.add(dedup_key)

        avail = {
            "checked": True,
            "available": True,
            "count": g["count"],
            "max_seeders": g["max_seeders"],
            "best_quality": g["best_quality"],
            "indexers": g["indexers"][:4],
            "checked_at": int(time.time()),
        }
        _save_avail(avail_key(kind, tmdb_id=card_item.get("tmdb_id"), tvdb_id=card_item.get("tvdb_id"), title=card_item["title"], year=card_item.get("year")), avail)
        card_item["indexer"] = avail
        items.append(card_item)

    _cache_write(cache_key, items)
    return items


# ── Main Discover Endpoint ───────────────────────────────────────────────────────────────

def _radarr_discover(arr_fn) -> list[dict]:
    cached = _cache_read("radarr_discover", 2 * 3600)
    if cached is not None:
        return cached
    try:
        raw = arr_fn("radarr", "GET", "/importlist/movie?includeRecommendations=true&includeTrending=true&includePopular=true", timeout=25) or []
    except Exception as e:
        log(f"radarr discover failed: {e}")
        return []
    out = [c for c in (_radarr_card(x) for x in raw) if c]
    _cache_write("radarr_discover", out)
    return out


def _matches_filters(item: dict, genre_id: int | None, min_rating: float, decade: str) -> bool:
    if genre_id and genre_id not in (item.get("genre_ids") or []):
        return False
    if min_rating > 0 and (item.get("rating") or 0) < min_rating:
        return False
    if decade:
        y = item.get("year") or 0
        if decade == "classic":
            if not y or y >= 1990:
                return False
        elif decade.isdigit():
            start = int(decade)
            if not (start <= y <= start + 9):
                return False
    return True


def _library_sets(arr_fn, jf_index: dict) -> dict:
    """Returns fast lookup maps for what's already in the library, downloading, or requested."""
    radarr_by_tmdb, sonarr_by_tvdb, sonarr_by_tmdb = {}, {}, {}
    downloading_radarr, downloading_sonarr = set(), set()
    try:
        for r in arr_fn("radarr", "GET", "/queue?pageSize=100", timeout=8).get("records", []):
            if r.get("movieId"):
                downloading_radarr.add(r["movieId"])
    except Exception:
        pass
    try:
        for r in arr_fn("sonarr", "GET", "/queue?pageSize=100", timeout=8).get("records", []):
            if r.get("seriesId"):
                downloading_sonarr.add(r["seriesId"])
    except Exception:
        pass
    try:
        for m in arr_fn("radarr", "GET", "/movie", timeout=8) or []:
            if m.get("tmdbId"):
                st = "downloading" if m.get("id") in downloading_radarr else ("available" if m.get("hasFile") else "requested")
                radarr_by_tmdb[str(m["tmdbId"])] = st
    except Exception:
        pass
    try:
        for s in arr_fn("sonarr", "GET", "/series", timeout=8) or []:
            stats = s.get("statistics") or {}
            st = "downloading" if s.get("id") in downloading_sonarr else ("available" if stats.get("episodeFileCount") else "requested")
            if s.get("tvdbId"):
                sonarr_by_tvdb[str(s["tvdbId"])] = st
            if s.get("tmdbId"):
                sonarr_by_tmdb[str(s["tmdbId"])] = st
    except Exception:
        pass
    return {
        "radarr": radarr_by_tmdb,
        "sonarr_tvdb": sonarr_by_tvdb,
        "sonarr_tmdb": sonarr_by_tmdb,
        "jf_tmdb": jf_index.get("by_tmdb", {}),
        "jf_tvdb": jf_index.get("by_tvdb", {}),
    }


def _enrich(item: dict, lib: dict) -> dict:
    out = {k: v for k, v in item.items() if not k.startswith("_")}
    tmdb = str(out["tmdb_id"]) if out.get("tmdb_id") else None
    tvdb = str(out["tvdb_id"]) if out.get("tvdb_id") else None
    if out["kind"] == "movie":
        jf_id = tmdb and lib["jf_tmdb"].get(tmdb)
        st = "available" if jf_id else (tmdb and lib["radarr"].get(tmdb))
    else:
        jf_id = tvdb and lib["jf_tvdb"].get(tvdb)
        st = "available" if jf_id else ((tvdb and lib["sonarr_tvdb"].get(tvdb)) or (tmdb and lib["sonarr_tmdb"].get(tmdb)))
    out["state"] = st or None
    out["jellyfin_id"] = jf_id or None
    if not out.get("indexer"):
        key = avail_key(out["kind"], tmdb_id=out.get("tmdb_id"), tvdb_id=out.get("tvdb_id"), title=out.get("title", ""), year=out.get("year"))
        out["indexer"] = cached_avail(key)
    return out


def _recent_seed_items(jf_call, uid: str, kind: str) -> list[dict]:
    """Gets up to 2 recent/watched movies or series from Jellyfin to power 'Because you watched…'."""
    jf_type = "Movie" if kind == "movie" else "Series"
    try:
        res = jf_call("GET", f"/Items?userId={uid}&Recursive=true&IncludeItemTypes={jf_type}&SortBy=DatePlayed,DateCreated&SortOrder=Descending&Limit=6&Fields=ProviderIds")
        out = []
        for it in (res.get("Items") or []):
            tmdb = (it.get("ProviderIds") or {}).get("Tmdb")
            if tmdb and str(tmdb).isdigit():
                out.append({"tmdb_id": int(tmdb), "name": it.get("Name")})
            if len(out) >= 2:
                break
        return out
    except Exception:
        return []


def discover(
    arr_fn,
    jf_call,
    uid: str | None,
    jf_index: dict,
    *,
    mode: str = "catalog",
    kind: str = "movie",
    genre: str = "",
    min_rating: float = 0.0,
    decade: str = "",
    page: int = 1,
) -> dict:
    start_availability_worker(arr_fn)
    cfg = get_config()
    has_tmdb = bool(cfg["tmdb_key"])
    kind = "series" if kind == "series" else "movie"
    mode = "indexers" if mode == "indexers" else "catalog"
    genre_id = int(genre) if genre.isdigit() else None
    page = max(1, min(20, int(page or 1)))
    genres_list = MOVIE_GENRES if kind == "movie" else SERIES_GENRES

    try:
        indexers_count = len(arr_fn("prowlarr", "GET", "/indexer", timeout=5) or [])
    except Exception:
        indexers_count = 0

    lib = _library_sets(arr_fn, jf_index)
    filtered = bool(genre_id or min_rating > 0 or decade)

    # ── Mode: En mis indexadores ─────────────────────────────────────────────────────────
    if mode == "indexers":
        if indexers_count == 0:
            return {
                "mode": "indexers",
                "kind": kind,
                "has_tmdb": has_tmdb,
                "region": cfg["region"],
                "indexers_count": 0,
                "genres": genres_list,
                "shelves": [],
                "items": [],
                "has_more": False,
            }

        feed_raw = prowlarr_feed(arr_fn, kind)
        feed = [_enrich(it, lib) for it in feed_raw]

        # Also pull catalog recommendations/trending that have already been verified available in Prowlarr.
        catalog_pool = []
        if has_tmdb:
            seg = "movie" if kind == "movie" else "tv"
            for ep in (f"/trending/{seg}/week", f"/{seg}/popular", f"/{seg}/top_rated"):
                try:
                    rows = (tmdb_get(ep) or {}).get("results") or []
                    catalog_pool.extend(c for c in (_tmdb_card(r, kind) for r in rows) if c)
                except Exception:
                    pass
        elif kind == "movie":
            catalog_pool = _radarr_discover(arr_fn)

        # Gently warm availability checks for popular titles so this mode keeps getting richer.
        schedule_availability_checks(catalog_pool, limit=6)

        verified_recs = []
        seen = {it.get("tmdb_id") or it.get("title", "").lower() for it in feed}
        for raw in catalog_pool:
            dedup = raw.get("tmdb_id") or raw.get("title", "").lower()
            if dedup in seen:
                continue
            item = _enrich(raw, lib)
            if item.get("indexer") and item["indexer"].get("available"):
                seen.add(dedup)
                verified_recs.append(item)

        all_items = feed + verified_recs
        if filtered:
            matched = [i for i in all_items if _matches_filters(i, genre_id, min_rating, decade)]
            return {
                "mode": "indexers",
                "kind": kind,
                "has_tmdb": has_tmdb,
                "region": cfg["region"],
                "indexers_count": indexers_count,
                "genres": genres_list,
                "shelves": [],
                "items": matched,
                "has_more": False,
            }

        shelves = []
        if feed:
            shelves.append({"id": "indexer-feed", "title_es": "Disponibles ahora en tus indexadores", "title_en": "Available now in your indexers", "items": feed})
        if verified_recs:
            shelves.append({"id": "indexer-recs", "title_es": "Recomendadas y verificadas", "title_en": "Verified recommendations", "items": verified_recs})
        return {
            "mode": "indexers",
            "kind": kind,
            "has_tmdb": has_tmdb,
            "region": cfg["region"],
            "indexers_count": indexers_count,
            "genres": genres_list,
            "shelves": shelves,
            "items": [],
            "has_more": False,
        }

    # ── Mode: Catálogo completo (Netflix-style recommendations + streaming platforms) ────
    if has_tmdb:
        seg = "movie" if kind == "movie" else "tv"
        if filtered:
            params = {
                "page": page,
                "sort_by": "vote_average.desc" if min_rating >= 8 else "popularity.desc",
                "vote_count.gte": 150 if min_rating >= 7 else 60,
            }
            if genre_id:
                params["with_genres"] = str(genre_id)
            if min_rating > 0:
                params["vote_average.gte"] = str(min_rating)
            if decade:
                date_field = "primary_release_date" if kind == "movie" else "first_air_date"
                if decade == "classic":
                    params[f"{date_field}.lte"] = "1989-12-31"
                elif decade.isdigit():
                    start = int(decade)
                    params[f"{date_field}.gte"] = f"{start}-01-01"
                    params[f"{date_field}.lte"] = f"{start + 9}-12-31"
            res = tmdb_get(f"/discover/{seg}", params=params) or {}
            cards = [_enrich(c, lib) for c in (_tmdb_card(r, kind) for r in (res.get("results") or [])) if c]
            if indexers_count > 0:
                schedule_availability_checks(cards, limit=4)
            return {
                "mode": "catalog",
                "kind": kind,
                "has_tmdb": True,
                "region": cfg["region"],
                "indexers_count": indexers_count,
                "genres": genres_list,
                "shelves": [],
                "items": cards,
                "has_more": page < min(20, int(res.get("total_pages") or 1)),
            }

        shelves = []
        to_warm = []
        # 1. Personalized "Because you watched…" from Jellyfin history
        if uid:
            for seed in _recent_seed_items(jf_call, uid, kind)[:1]:
                try:
                    rec_rows = (tmdb_get(f"/{seg}/{seed['tmdb_id']}/recommendations") or {}).get("results") or []
                    rec_cards = [_enrich(c, lib) for c in (_tmdb_card(r, kind) for r in rec_rows[:18]) if c]
                    if rec_cards:
                        shelves.append({
                            "id": f"because-{seed['tmdb_id']}",
                            "title_es": f"Porque viste {seed['name']}",
                            "title_en": f"Because you watched {seed['name']}",
                            "items": rec_cards,
                        })
                        to_warm.extend(rec_cards[:4])
                except Exception:
                    pass

        # 2. Trending this week
        trend_rows = (tmdb_get(f"/trending/{seg}/week") or {}).get("results") or []
        trend_cards = [_enrich(c, lib) for c in (_tmdb_card(r, kind) for r in trend_rows[:20]) if c]
        if trend_cards:
            shelves.append({"id": "trending", "title_es": "Tendencias esta semana", "title_en": "Trending this week", "items": trend_cards})
            to_warm.extend(trend_cards[:6])

        # 3. Top rated
        top_rows = (tmdb_get(f"/{seg}/top_rated") or {}).get("results") or []
        top_cards = [_enrich(c, lib) for c in (_tmdb_card(r, kind) for r in top_rows[:20]) if c]
        if top_cards:
            shelves.append({"id": "top", "title_es": "Imprescindibles mejor valoradas", "title_en": "Top rated essentials", "items": top_cards})

        # 4. Hidden gems (high rating, not the same 10 mega-blockbusters)
        gems_rows = (tmdb_get(f"/discover/{seg}", params={"sort_by": "vote_average.desc", "vote_average.gte": "7.5", "vote_count.gte": 350, "vote_count.lte": 4500}) or {}).get("results") or []
        gems_cards = [_enrich(c, lib) for c in (_tmdb_card(r, kind) for r in gems_rows[:20]) if c]
        if gems_cards:
            shelves.append({"id": "gems", "title_es": "Joyas muy bien valoradas", "title_en": "Acclaimed hidden gems", "items": gems_cards})

        # 5. Popular
        pop_rows = (tmdb_get(f"/{seg}/popular") or {}).get("results") or []
        pop_cards = [_enrich(c, lib) for c in (_tmdb_card(r, kind) for r in pop_rows[:20]) if c]
        if pop_cards:
            shelves.append({"id": "popular", "title_es": "Populares ahora", "title_en": "Popular right now", "items": pop_cards})

        if indexers_count > 0:
            schedule_availability_checks(to_warm, limit=6)

        return {
            "mode": "catalog",
            "kind": kind,
            "has_tmdb": True,
            "region": cfg["region"],
            "indexers_count": indexers_count,
            "genres": genres_list,
            "shelves": shelves,
            "items": [],
            "has_more": False,
        }

    # ── Zero-config fallback without TMDB key (Radarr Discover proxy) ────────────────────
    if kind == "movie":
        raw = _radarr_discover(arr_fn)
        if indexers_count > 0:
            schedule_availability_checks(raw, limit=6)
        if filtered:
            matched = [_enrich(c, lib) for c in raw if _matches_filters(c, genre_id, min_rating, decade)]
            return {
                "mode": "catalog",
                "kind": "movie",
                "has_tmdb": False,
                "region": cfg["region"],
                "indexers_count": indexers_count,
                "genres": genres_list,
                "shelves": [],
                "items": matched,
                "has_more": False,
            }
        recs = [_enrich(c, lib) for c in raw if c.get("_rec")][:20]
        trend = [_enrich(c, lib) for c in raw if c.get("_trend")][:20]
        pop = [_enrich(c, lib) for c in raw if c.get("_pop")][:20]
        top = [_enrich(c, lib) for c in sorted(raw, key=lambda x: (x.get("rating") or 0), reverse=True) if (c.get("rating") or 0) >= 7.2][:20]
        shelves = []
        if recs:
            shelves.append({"id": "recs", "title_es": "Recomendadas según tu biblioteca", "title_en": "Recommended for your library", "items": recs})
        if trend:
            shelves.append({"id": "trending", "title_es": "Tendencias", "title_en": "Trending", "items": trend})
        if top:
            shelves.append({"id": "top", "title_es": "Mejor valoradas", "title_en": "Top rated", "items": top})
        if pop:
            shelves.append({"id": "popular", "title_es": "Populares", "title_en": "Popular", "items": pop})
        return {
            "mode": "catalog",
            "kind": "movie",
            "has_tmdb": False,
            "region": cfg["region"],
            "indexers_count": indexers_count,
            "genres": genres_list,
            "shelves": shelves,
            "items": [],
            "has_more": False,
        }

    # Series without TMDB key: still return Prowlarr feed if available.
    feed = [_enrich(it, lib) for it in prowlarr_feed(arr_fn, "series")] if indexers_count > 0 else []
    shelves = [{"id": "series-feed", "title_es": "Series en tus indexadores", "title_en": "Series in your indexers", "items": feed}] if feed else []
    return {
        "mode": "catalog",
        "kind": "series",
        "has_tmdb": False,
        "region": cfg["region"],
        "indexers_count": indexers_count,
        "genres": genres_list,
        "shelves": shelves,
        "items": [],
        "has_more": False,
    }


def surprise_pick(arr_fn, jf_call, uid: str | None, jf_index: dict, *, mode: str = "catalog", kind: str = "movie", genre: str = "", min_rating: float = 7.0, decade: str = "") -> dict | None:
    """Picks one great unwatched title matching the active filters and returns it with live
    indexer + streaming platform availability."""
    data = discover(arr_fn, jf_call, uid, jf_index, mode=mode, kind=kind, genre=genre, min_rating=min_rating, decade=decade)
    pool = list(data.get("items") or [])
    for sh in data.get("shelves") or []:
        pool.extend(sh.get("items") or [])
    # Prefer titles not already requested/downloading, and rated >= 7 if possible
    fresh = [i for i in pool if i.get("state") not in ("downloading", "requested")]
    good = [i for i in fresh if (i.get("rating") or 0) >= 7.0] or fresh or pool
    if not good:
        return None
    pick = dict(random.choice(good[:30]))
    pick["indexer"] = check_prowlarr(
        arr_fn,
        kind=pick["kind"],
        title=pick.get("original_title") or pick["title"],
        year=pick.get("year"),
        tmdb_id=pick.get("tmdb_id"),
        tvdb_id=pick.get("tvdb_id"),
        imdb_id=pick.get("imdb_id"),
    )
    pick["providers"] = watch_providers(pick["kind"], pick.get("tmdb_id"))
    return pick
