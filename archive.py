"""The archive: what each person has seen, their ratings and where they stopped, kept apart from
the files, so uninstalling a film keeps its record and downloading it again picks up from there.

One SQLite file (<data>/archive.db) and its own copy of every poster (<data>/archive-art), both in
TPCloud's nightly backup. Jellyfin stays in charge of playback: every minute its progress is copied
here (the TV counts too). Only a title that comes back after being uninstalled goes the other way."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone

from common import DATA, PREFIX, log

DB = os.path.join(DATA, "archive.db")
ART = os.path.join(DATA, "archive-art")
ID_RE = re.compile(r"^(movie|series)-(tmdb|tvdb|jf)-([A-Za-z0-9]{1,64})$")
_lock = threading.RLock()
_ready = False
_art_tried: set[str] = set()

SCHEMA = """
CREATE TABLE IF NOT EXISTS titles (
  user_id TEXT NOT NULL,
  id TEXT NOT NULL,                       -- movie-tmdb-123, series-tvdb-456
  kind TEXT NOT NULL,
  title TEXT NOT NULL,
  original_title TEXT,
  year INTEGER,
  overview TEXT,
  genres TEXT NOT NULL DEFAULT '[]',
  runtime_min INTEGER,
  public_rating REAL,
  tmdb TEXT, tvdb TEXT, imdb TEXT,
  rating INTEGER CHECK (rating BETWEEN 1 AND 10),
  watched INTEGER NOT NULL DEFAULT 0,
  watched_at REAL,
  last_played_at REAL,
  position_ticks INTEGER NOT NULL DEFAULT 0,
  runtime_ticks INTEGER NOT NULL DEFAULT 0,
  episodes TEXT NOT NULL DEFAULT '{}',    -- "1x2": {played, ticks, id (Jellyfin's, while installed)}
  jf_id TEXT,
  installed INTEGER NOT NULL DEFAULT 0,
  uninstalled_at REAL,
  added_at REAL NOT NULL,
  updated_at REAL NOT NULL,
  PRIMARY KEY (user_id, id)
);
"""
COLUMNS = {
    "kind", "title", "original_title", "year", "overview", "genres", "runtime_min", "public_rating", "tmdb", "tvdb",
    "imdb", "rating", "watched", "watched_at", "last_played_at", "position_ticks", "runtime_ticks", "episodes", "jf_id",
    "installed", "uninstalled_at",
}
JSON_COLUMNS = {"genres", "episodes"}


@contextmanager
def _db():
    global _ready
    with _lock:
        con = sqlite3.connect(DB, timeout=30)
        con.row_factory = sqlite3.Row
        try:
            if not _ready:
                con.executescript(SCHEMA)
                os.chmod(DB, 0o600)
                _ready = True
            with con:
                yield con
        finally:
            con.close()


# ── Records ──────────────────────────────────────────────────────────────────────────────

def make_id(kind: str, tmdb=None, tvdb=None, jf_id: str | None = None) -> str:
    """Films by TMDB, series by TVDB (Radarr's and Sonarr's own ids), whatever there is otherwise."""
    order = (("tmdb", tmdb), ("tvdb", tvdb)) if kind == "movie" else (("tvdb", tvdb), ("tmdb", tmdb))
    for source, value in (*order, ("jf", jf_id)):
        if value:
            out = f"{kind}-{source}-{value}"
            if ID_RE.match(out):
                return out
    raise ValueError("This title has no id to be archived under")


def _row(row) -> dict | None:
    if row is None:
        return None
    out = dict(row)
    for c in JSON_COLUMNS:
        out[c] = json.loads(out[c])
    return out


def get(user: str, id: str) -> dict | None:
    with _db() as con:
        return _row(con.execute("SELECT * FROM titles WHERE user_id = ? AND id = ?", (user, id)).fetchone())


def records(user: str) -> list[dict]:
    with _db() as con:
        return [_row(r) for r in con.execute("SELECT * FROM titles WHERE user_id = ?", (user,))]


def save(user: str, id: str, values: dict) -> dict:
    """Creates or changes a record; nothing is written when nothing changes."""
    unknown = set(values) - COLUMNS
    if unknown:
        raise ValueError(f"unknown archive fields: {unknown}")
    with _db() as con:
        old = _row(con.execute("SELECT * FROM titles WHERE user_id = ? AND id = ?", (user, id)).fetchone())
        changed = {k: v for k, v in values.items() if old is None or old[k] != v}
        if old and not changed:
            return old
        now = time.time()
        stored = {k: json.dumps(v, ensure_ascii=False) if k in JSON_COLUMNS else v for k, v in changed.items()}
        stored["updated_at"] = now
        if old is None:
            stored.update(user_id=user, id=id, added_at=now)
            con.execute(f"INSERT INTO titles ({', '.join(stored)}) VALUES ({', '.join('?' * len(stored))})", tuple(stored.values()))
        else:
            con.execute(f"UPDATE titles SET {', '.join(f'{k} = ?' for k in stored)} WHERE user_id = ? AND id = ?",
                        (*stored.values(), user, id))
        return _row(con.execute("SELECT * FROM titles WHERE user_id = ? AND id = ?", (user, id)).fetchone())


def remove(user: str, id: str) -> None:
    with _db() as con:
        con.execute("DELETE FROM titles WHERE user_id = ? AND id = ?", (user, id))
        if not con.execute("SELECT 1 FROM titles WHERE id = ?", (id,)).fetchone():
            for kind in ("poster", "backdrop"):
                try:
                    os.remove(_art_path(kind, id))
                except OSError:
                    pass
            _art_tried.discard(id)


def forget(user: str) -> None:
    """The account is gone, and its archive with it."""
    with _db() as con:
        con.execute("DELETE FROM titles WHERE user_id = ?", (user,))


def rate(user: str, id: str, rating: int | None) -> dict:
    """1 to 10 (5 stars with halves), or None to take it off. A rated title counts as seen."""
    if rating is not None and (not isinstance(rating, int) or isinstance(rating, bool) or not 1 <= rating <= 10):
        raise ValueError("A rating goes from 1 to 10")
    rec = get(user, id)
    if rec is None:
        raise ValueError("Not in the archive")
    values: dict = {"rating": rating}
    if rating is not None and not rec["watched"]:
        values.update(watched=1, watched_at=rec["last_played_at"] or time.time())
    return save(user, id, values)


def set_watched(user: str, id: str, watched: bool) -> None:
    rec = get(user, id)
    if rec is None:
        return
    if watched:
        save(user, id, {"watched": 1, "watched_at": rec["watched_at"] or time.time(), "position_ticks": 0})
    elif rec["rating"] is None and rec["installed"]:
        remove(user, id)
    else:
        save(user, id, {"watched": 0, "watched_at": None, "position_ticks": 0})


# ── Posters ──────────────────────────────────────────────────────────────────────────────

def _art_path(kind: str, id: str) -> str:
    return os.path.join(ART, f"{kind}_{id}.img")


def art(kind: str, id: str) -> bytes | None:
    if kind not in ("poster", "backdrop") or not ID_RE.match(id):
        raise ValueError("Invalid artwork request")
    for k in dict.fromkeys((kind, "poster")):
        try:
            with open(_art_path(k, id), "rb") as f:
                return f.read()
        except OSError:
            continue
    return None


def keep_art(id: str, fetch, force: bool = False) -> None:
    """Keeps its own poster and backdrop. `fetch(kind)` gives the bytes; tried once per start."""
    missing = [k for k in ("poster", "backdrop") if not os.path.isfile(_art_path(k, id))]
    if not missing or (id in _art_tried and not force):
        return
    _art_tried.add(id)
    os.makedirs(ART, exist_ok=True)
    for kind in missing:
        try:
            data = fetch(kind)
            if not data:
                continue
            tmp = f"{_art_path(kind, id)}.{threading.get_ident()}.tmp"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, _art_path(kind, id))
        except Exception as e:
            log(f"archive: no {kind} for {id}: {e}")


# ── From Jellyfin ────────────────────────────────────────────────────────────────────────

def _when(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        # Jellyfin writes seven decimals; the date up to the second is enough.
        return datetime.fromisoformat(iso[:19]).replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def _iso(ts: float | None) -> str:
    return datetime.fromtimestamp(ts or time.time(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def id_of(item: dict) -> str:
    p = item.get("ProviderIds") or {}
    return make_id("series" if item["Type"] == "Series" else "movie", p.get("Tmdb"), p.get("Tvdb"), item["Id"])


def _describe(item: dict) -> dict:
    p = item.get("ProviderIds") or {}
    ticks = item.get("RunTimeTicks") or 0
    out = {
        "kind": "series" if item["Type"] == "Series" else "movie",
        "title": item.get("Name") or "?",
        "original_title": item.get("OriginalTitle"),
        "year": item.get("ProductionYear"),
        "overview": item.get("Overview"),
        "genres": (item.get("Genres") or [])[:6],
        "runtime_min": round(ticks / 600_000_000) or None,
        "public_rating": round(item["CommunityRating"], 1) if item.get("CommunityRating") else None,
        "tmdb": p.get("Tmdb"), "tvdb": p.get("Tvdb"), "imdb": p.get("Imdb"),
    }
    return {k: v for k, v in out.items() if v}


def _untouched(data: dict) -> bool:
    return not (data.get("Played") or data.get("PlaybackPositionTicks") or data.get("PlayCount") or data.get("LastPlayedDate"))


def _push(jf, uid: str, item_id: str, played: bool, ticks: int, when: float | None) -> None:
    jf("POST", f"/UserItems/{item_id}/UserData?userId={uid}", {
        "Played": played, "PlaybackPositionTicks": ticks, "PlayCount": 1 if played else 0, "LastPlayedDate": _iso(when)})


def observe(user: str, uid: str, item: dict, jf, episodes: list[dict] | None = None, always: bool = False) -> dict | None:
    """Copies what Jellyfin knows of one title into the archive (or gives it back what the archive
    kept, when the title has just returned). `always` archives it even if it was never started."""
    id = id_of(item)
    rec = get(user, id)
    data = item.get("UserData") or {}
    back = bool(rec) and (not rec["installed"] or rec["jf_id"] != item["Id"])
    played, ticks, when = bool(data.get("Played")), data.get("PlaybackPositionTicks") or 0, _when(data.get("LastPlayedDate"))
    values = {**_describe(item), "jf_id": item["Id"], "installed": 1, "uninstalled_at": None}

    if item["Type"] == "Series":
        known = {k: dict(v) for k, v in (rec["episodes"] if rec else {}).items()}
        here = set()
        for ep in episodes or []:
            if ep.get("IndexNumber") is None:
                continue
            key, d = f"{ep.get('ParentIndexNumber') or 0}x{ep['IndexNumber']}", ep.get("UserData") or {}
            here.add(key)
            old = known.get(key)
            if old and old.get("id") != ep["Id"] and _untouched(d) and (old["played"] or old["ticks"]):
                _push(jf, uid, ep["Id"], old["played"], old["ticks"], rec["last_played_at"])
                old["id"] = ep["Id"]
            elif old or d.get("Played") or d.get("PlaybackPositionTicks"):
                seen = bool(d.get("Played"))
                known[key] = {"played": seen or bool(old and old["played"]), "ticks": 0 if seen else d.get("PlaybackPositionTicks") or 0, "id": ep["Id"]}
            when = max(filter(None, (when, _when(d.get("LastPlayedDate")))), default=None)
        for key, e in known.items():
            if key not in here:
                e["id"] = None
        values["episodes"] = known
        active = played or bool(known)
        played = played and bool(here)
    else:
        if back and _untouched(data) and (rec["watched"] or rec["position_ticks"]):
            # A film left halfway goes back halfway, even if it had been seen before.
            _push(jf, uid, item["Id"], bool(rec["watched"] and not rec["position_ticks"]), rec["position_ticks"], rec["last_played_at"])
            return save(user, id, values)
        values["position_ticks"] = 0 if played else ticks
        values["runtime_ticks"] = item.get("RunTimeTicks") or 0
        active = played or ticks > 0

    if rec is None and not active and not always:
        return None
    if when:
        values["last_played_at"] = when
    if played and not (rec and rec["watched"]):  # seen once is seen: watching it again doesn't undo it
        values.update(watched=1, watched_at=when or time.time())
    return save(user, id, values)


FIELDS = "Fields=ProviderIds,Overview,Genres,OriginalTitle&EnableImages=false&EnableUserData=true"


def sync_user(user: str, uid: str, jf, fetch_art, skip: set[str]) -> None:
    items = jf("GET", f"/Items?userId={uid}&Recursive=true&IncludeItemTypes=Movie,Series&{FIELDS}")["Items"]
    by_series: dict[str, list] = {}
    if any(i["Type"] == "Series" for i in items):
        for ep in jf("GET", f"/Items?userId={uid}&Recursive=true&IncludeItemTypes=Episode&EnableImages=false&EnableUserData=true")["Items"]:
            by_series.setdefault(ep.get("SeriesId") or "", []).append(ep)
    present = set()
    for item in items:
        if item["Id"] in skip:  # just uninstalled: Jellyfin is still letting go of it
            continue
        present.add(item["Id"])
        try:
            rec = observe(user, uid, item, jf, by_series.get(item["Id"]))
            if rec:
                keep_art(rec["id"], lambda kind, i=item["Id"]: fetch_art(kind, i))
        except Exception as e:
            log(f"archive: {item.get('Name')}: {e}")
    for rec in records(user):
        if rec["installed"] and rec["jf_id"] not in present:
            mark_uninstalled(user, rec["id"])


def mark_uninstalled(user: str, id: str) -> None:
    rec = get(user, id)
    if rec and rec["installed"]:
        episodes = {k: {**e, "id": None} for k, e in rec["episodes"].items()}
        save(user, id, {"installed": 0, "uninstalled_at": time.time(), "episodes": episodes})


def sync_forever(users_fn, jf, fetch_art, skip_fn, every: float = 60) -> None:
    def loop():
        while True:
            try:
                for user, uid in users_fn():
                    sync_user(user, uid, jf, fetch_art, skip_fn())
            except Exception as e:  # Jellyfin restarting: next round
                log(f"archive: sync failed: {e}")
            time.sleep(every)
    threading.Thread(target=loop, daemon=True).start()


# ── For the page ─────────────────────────────────────────────────────────────────────────

def card(rec: dict) -> dict:
    ticks, total = rec["position_ticks"], rec["runtime_ticks"]
    seen = sum(1 for e in rec["episodes"].values() if e["played"])
    started = ticks > 0 or (rec["kind"] == "series" and bool(rec["episodes"]))
    version = int(rec["added_at"])
    return {
        "archive_id": rec["id"],
        "id": rec["jf_id"] if rec["installed"] else None,
        "kind": rec["kind"],
        "type": "Series" if rec["kind"] == "series" else "Movie",
        "name": rec["title"],
        "original_title": rec["original_title"],
        "year": rec["year"],
        "overview": rec["overview"] or "",
        "genres": rec["genres"],
        "runtime_min": rec["runtime_min"],
        "rating": rec["public_rating"],
        "tmdb_id": int(rec["tmdb"]) if (rec["tmdb"] or "").isdigit() else None,
        "tvdb_id": int(rec["tvdb"]) if (rec["tvdb"] or "").isdigit() else None,
        "my_rating": rec["rating"],
        "status": "watched" if rec["watched"] else "watching" if started else "saved",
        "watched_at": rec["watched_at"],
        "last_played_at": rec["last_played_at"],
        "position_min": round(ticks / 600_000_000) if ticks else 0,
        "progress": round(100 * ticks / total, 1) if ticks and total else 0,
        "episodes_watched": seen,
        "installed": bool(rec["installed"]),
        "added_at": rec["added_at"],
        "image": f"{PREFIX}/api/archive/art/poster/{rec['id']}?v={version}",
        "backdrop": f"{PREFIX}/api/archive/art/backdrop/{rec['id']}?v={version}",
    }


def cards(user: str) -> list[dict]:
    out = [card(r) for r in records(user)]
    out.sort(key=lambda c: c["watched_at"] or c["last_played_at"] or c["added_at"], reverse=True)
    return out
