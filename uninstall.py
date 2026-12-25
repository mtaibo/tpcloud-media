"""Uninstalling a title for real: its file in the library, Radarr's or Sonarr's entry (so it isn't
downloaded again) and the download it came from. A finished download is hard-linked into the
library, so its space only comes back when both names are gone.

A download is only removed when it holds nothing else: one shared with another title stays, and the
answer says how much is still taken."""

from __future__ import annotations

import os
import shutil
import threading
import time

from common import STORAGE, base, downloads, log, request

VIDEO = (".mkv", ".mp4", ".m4v", ".avi", ".mov", ".wmv", ".mpg", ".mpeg", ".ts", ".m2ts", ".mts", ".iso", ".webm", ".ogv")
BIG = 50 * 1024 * 1024  # files worth following until their space is back
CATEGORIES = {"radarr", "tv-sonarr"}
lock = threading.Lock()


def qbit(method: str, path: str, form: dict | None = None):
    return request(method, f"{base('qbittorrent')}/api/v2{path}", form=form, timeout=20)


def _files(path: str | None) -> list[str]:
    if not path or os.path.islink(path):
        return []
    if os.path.isfile(path):
        return [path]
    return [os.path.join(root, n) for root, _, names in os.walk(path) for n in names]


def _stats(paths) -> dict[str, os.stat_result]:
    out = {}
    for p in paths:
        try:
            out[p] = os.lstat(p)
        except OSError:
            pass
    return out


def _inode(st: os.stat_result) -> tuple[int, int]:
    return st.st_dev, st.st_ino


def _shared(files: dict, mine: set, is_movie: bool, known: bool) -> bool:
    """Whether a download also holds something else. `known`: Radarr or Sonarr say it was only for this."""
    videos = [st for p, st in files.items() if p.lower().endswith(VIDEO)]
    if any(st.st_nlink > 1 and _inode(st) not in mine for st in videos):
        return True
    if known or not is_movie:
        return False
    biggest = max((st.st_size for st in videos if _inode(st) in mine), default=0)
    return any(_inode(st) not in mine and st.st_size > biggest / 2 for st in videos)


def _own_hashes(arr, app: str, entry_id: int) -> set[str]:
    """The downloads made for this title and no other, from Radarr's or Sonarr's history."""
    what, field = ("movie", "movieId") if app == "radarr" else ("series", "seriesId")
    hashes = {h["downloadId"] for h in arr(app, "GET", f"/history/{what}?{field}={entry_id}") or [] if h.get("downloadId")}
    out = set()
    for h in hashes:
        rows = arr(app, "GET", f"/history?pageSize=500&downloadId={h}").get("records", [])
        if {r.get(field) for r in rows if r.get("downloadId") == h} <= {entry_id}:
            out.add(h.lower())
    return out


def _torrents() -> list[dict]:
    out = []
    for t in qbit("GET", "/torrents/info") or []:
        names = [f["name"] for f in qbit("GET", f"/torrents/files?hash={t['hash']}") or []]
        roots = [r for r in (t.get("save_path"), t.get("download_path")) if r]
        paths = [os.path.normpath(os.path.join(r, n + end)) for r in roots for n in names for end in ("", ".!qB")]
        out.append({"hash": t["hash"].lower(), "name": t.get("name"), "files": _stats(paths)})
    return out


def _leftovers(mine: set, torrents: list[dict], is_movie: bool) -> list[str]:
    """Copies in downloads/ that qBittorrent doesn't manage (any more): the whole download when it's
    only this title, just the file otherwise."""
    root = downloads("complete")
    managed = {p for t in torrents for p in t["files"]}
    out = []
    for path, st in _stats(_files(root)).items():
        if _inode(st) not in mine or path in managed:
            continue
        parts = os.path.relpath(path, root).split(os.sep)
        depth = 2 if parts[0] in CATEGORIES and len(parts) > 1 else 1
        entry = os.path.join(root, *parts[:depth])
        inside = _stats(_files(entry))
        whole = not (managed & set(inside)) and not _shared(inside, mine, is_movie, False)
        pick = entry if whole else path
        if pick not in out:
            out.append(pick)
    return out


def _inside(path: str, root: str) -> bool:
    return os.path.realpath(path).startswith(os.path.realpath(root) + os.sep)


def _delete(path: str, root: str) -> None:
    if not _inside(path, root):
        raise PermissionError(path)
    if os.path.isdir(path):
        shutil.rmtree(path)
    elif os.path.exists(path):
        os.remove(path)


def run(arr, app: str, entry: dict | None, folder: str | None, library_root: str) -> dict:
    """`entry` is Radarr's or Sonarr's (None if they don't know it), `folder` the film's or series'
    in the library. Everything that can say no is asked before anything is deleted."""
    is_movie = app == "radarr"
    if folder and not _inside(folder, library_root):
        raise PermissionError(folder)
    library_files = _stats(_files(folder))
    mine = {_inode(st) for st in library_files.values()}
    torrents = _torrents()
    own = _own_hashes(arr, app, entry["id"]) if entry else set()
    going, staying = [], []
    for t in torrents:
        by_history = t["hash"] in own
        if not by_history and not any(_inode(st) in mine for st in t["files"].values()):
            continue
        (staying if _shared(t["files"], mine, is_movie, by_history) else going).append(t)
    leftovers = _leftovers(mine, torrents, is_movie)

    doomed = dict(library_files)
    for t in going:
        doomed.update(t["files"])
    for path in leftovers:
        doomed.update(_stats(_files(path)))
    # Held open so their link count can be read after they're gone: 0 means the space is back.
    held, seen = [], set()
    try:
        for path, st in doomed.items():
            if st.st_size >= BIG and _inode(st) not in seen:
                seen.add(_inode(st))
                try:
                    held.append((os.open(path, os.O_RDONLY), st.st_size))
                except OSError:
                    pass

        if entry:  # first, so nothing downloads it again meanwhile; if it fails, nothing is lost
            what = "movie" if is_movie else "series"
            arr(app, "DELETE", f"/{what}/{entry['id']}?deleteFiles=true&addImportExclusion=false", timeout=60)
        if going:
            qbit("POST", "/torrents/delete", {"hashes": "|".join(t["hash"] for t in going), "deleteFiles": "true"})
        problems = []
        for path, root in [(p, os.path.join(STORAGE, "downloads")) for p in leftovers] + ([(folder, library_root)] if folder else []):
            try:
                _delete(path, root)
            except OSError as e:
                problems.append(str(e))
                log(f"uninstall: {path}: {e}")

        shared = {_inode(st) for t in staying for st in t["files"].values()}
        leaving = [fd for fd, _ in held if _inode(os.fstat(fd)) not in shared]
        deadline = time.time() + 20  # qBittorrent deletes in its own time
        while time.time() < deadline and any(os.fstat(fd).st_nlink for fd in leaving):
            time.sleep(0.25)
        freed = sum(size for fd, size in held if os.fstat(fd).st_nlink == 0)
        kept = sum(size for fd, size in held if os.fstat(fd).st_nlink)
    finally:
        for fd, _ in held:
            os.close(fd)
    if folder and os.path.exists(folder):
        raise OSError(f"{folder} couldn't be deleted: {'; '.join(problems)}")
    return {"freed_bytes": freed, "kept_bytes": kept, "torrents": len(going), "shared": [t["name"] for t in staying]}
