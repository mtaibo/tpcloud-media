"""English subtitles as text for every film and episode that only brings them as pictures.

A Blu-ray's subtitles are images (PGS). A player that can't draw them, which is most of them, has
the server paint them into the video: a full 4K re-encode that a small server can't keep up with.
This reads the images with Tesseract, once, and leaves an .en.srt beside the video: text any
player shows on its own, with the video untouched."""

from __future__ import annotations

import json
import os
import re
import struct
import subprocess
import tempfile
import threading
import time

from common import ARTIFACTS, DATA, STORAGE, library, log
from remux import EVERY, SETTLED, probe, tool

TEXT = ("subrip", "ass", "ssa", "mov_text", "webvtt", "text")
ENGLISH = ("eng", "en")
PARTIAL = re.compile(r"forced|comment|sign|song", re.I)
SDH = re.compile(r"sdh|\bcc\b|hearing", re.I)
BATCH = 100  # images Tesseract reads per run
MARGIN = 20  # white pixels around the text


# ── The images ───────────────────────────────────────────────────────────────────────────

def _rle(data: bytes, width: int, height: int) -> list[bytes]:
    """A PGS object's rows of palette indexes."""
    rows, row, i, n = [], bytearray(), 0, len(data)
    while i < n and len(rows) < height:
        b = data[i]
        i += 1
        if b:
            row.append(b)
            continue
        if i >= n:
            break
        flags = data[i]
        i += 1
        if not flags:
            rows.append(bytes(row[:width].ljust(width, b"\0")))
            row = bytearray()
            continue
        run = flags & 0x3F
        if flags & 0x40:
            run = run << 8 | data[i]
            i += 1
        color = 0
        if flags & 0x80:
            color = data[i]
            i += 1
        row += bytes([color]) * run
    while len(rows) < height:
        rows.append(bytes(row[:width].ljust(width, b"\0")))
        row = bytearray()
    return rows


def _image(placed: list, objects: dict, palette: bytes) -> bytes | None:
    """What's on screen as a PGM, dark text on white; None when there's nothing to read."""
    parts = [(x, y, *objects[ident]) for ident, x, y in placed if ident in objects]
    if not parts:
        return None
    left, top = min(p[0] for p in parts), min(p[1] for p in parts)
    width = max(x + w for x, _, w, _, _ in parts) - left + 2 * MARGIN
    height = max(y + h for _, y, _, h, _ in parts) - top + 2 * MARGIN
    canvas = bytearray(b"\xff") * (width * height)
    for x, y, w, h, data in parts:
        for n, row in enumerate(_rle(data, w, h)):
            at = (y - top + MARGIN + n) * width + x - left + MARGIN
            canvas[at:at + w] = row.translate(palette)
    if min(canvas) > 128:
        return None
    return b"P5 %d %d 255\n" % (width, height) + bytes(canvas)


def cues(sup: bytes) -> list[tuple[float, float, bytes]]:
    """(start, end, image) of every subtitle in a PGS stream."""
    out, at = [], 0
    objects: dict[int, tuple[int, int, bytes]] = {}
    palettes: dict[int, bytearray] = {}
    placed, palette_id, when, partial = [], 0, 0.0, None
    showing = None  # (start, image)
    while at + 13 <= len(sup) and sup[at:at + 2] == b"PG":
        pts, _, kind, size = struct.unpack_from(">IIBH", sup, at + 2)
        body = sup[at + 13:at + 13 + size]
        at += 13 + size
        if kind == 0x16 and len(body) >= 11:  # what's shown from now on
            when, palette_id, placed = pts / 90000, body[9], []
            if body[7] & 0x80:
                objects, palettes = {}, {}
            pos = 11
            for _ in range(body[10]):
                ident, _, flags, x, y = struct.unpack_from(">HBBHH", body, pos)
                placed.append((ident, x, y))
                pos += 16 if flags & 0x80 else 8
        elif kind == 0x14:
            table = palettes.setdefault(body[0], bytearray(b"\xff") * 256)
            for i in range(2, len(body) - 4, 5):
                index, luma, _, _, alpha = body[i:i + 5]
                table[index] = 255 - luma * alpha // 255
        elif kind == 0x15 and len(body) >= 4:
            ident, _, flags = struct.unpack_from(">HBB", body)
            if flags & 0x80:
                partial = (ident, *struct.unpack_from(">HH", body, 7), bytearray(body[11:]))
            elif partial and partial[0] == ident:
                partial[3].extend(body[4:])
            if flags & 0x40 and partial:
                objects[ident] = (partial[1], partial[2], bytes(partial[3]))
                partial = None
        elif kind == 0x80:
            image = _image(placed, objects, bytes(palettes.get(palette_id, b"\xff" * 256))) if placed else None
            if showing and image == showing[1]:
                continue  # the same picture again, for whoever jumps in here
            if showing:
                out.append((showing[0], when, showing[1]))
            showing = (when, image) if image else None
    if showing:
        out.append((showing[0], showing[0] + 4, showing[1]))
    return [c for c in out if c[1] > c[0]]


# ── The text ─────────────────────────────────────────────────────────────────────────────

def read_images(images: list[bytes]) -> list[str]:
    out = []
    env = {**os.environ, "OMP_THREAD_LIMIT": "1"}
    with tempfile.TemporaryDirectory() as folder:
        # Tesseract wants the language in the file's name; TPCloud saves it under the artifact's.
        os.symlink(os.path.join(ARTIFACTS, "tessdata", "tessdata"), os.path.join(folder, "eng.traineddata"))
        for first in range(0, len(images), BATCH):
            names = []
            for n, image in enumerate(images[first:first + BATCH]):
                names.append(os.path.join(folder, f"{n}.pgm"))
                with open(names[-1], "wb") as f:
                    f.write(image)
            listing = os.path.join(folder, "list.txt")
            with open(listing, "w") as f:
                f.write("\n".join(names) + "\n")
            done = subprocess.run(
                ["nice", "-n", "15", os.path.join(ARTIFACTS, "tesseract", "tesseract"), listing, "stdout",
                 "--tessdata-dir", folder, "-l", "eng", "--psm", "6", "--dpi", "150", "-c", "page_separator=\f"],
                check=True, capture_output=True, env=env, timeout=1800)
            pages = done.stdout.decode(errors="replace").split("\f")  # between pages, not after the last
            if len(pages) != len(names):
                raise RuntimeError(f"tesseract read {len(pages)} of {len(names)} images")
            out += pages
    return out


def tidy(text: str) -> str:
    """Tesseract's usual slips with subtitles."""
    lines = []
    for line in text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').splitlines():
        line = re.sub(r"\s+", " ", line).strip().replace("|", "I")
        line = re.sub(r"^[-–—_~=]\s*(?=\S)", "- ", line)
        if re.search(r"\w|♪|\.\.\.|\?|!", line):
            lines.append(line)
    return "\n".join(lines)


def srt(timed: list[tuple[float, float, str]]) -> str:
    def stamp(t: float) -> str:
        ms = round(t * 1000)
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"

    merged: list[list] = []
    for start, end, text in timed:
        if not text:
            continue
        if merged and merged[-1][2] == text and start - merged[-1][1] < 0.1:
            merged[-1][1] = end
        else:
            merged.append([start, end, text])
    return "".join(f"{n}\n{stamp(a)} --> {stamp(b)}\n{text}\n\n" for n, (a, b, text) in enumerate(merged, 1))


# ── The library ──────────────────────────────────────────────────────────────────────────

def _tags(s: dict) -> tuple[str, str]:
    tags = {k.lower(): v for k, v in (s.get("tags") or {}).items()}
    return tags.get("language", "").lower(), tags.get("title", "")


def wanted(info: dict) -> list[tuple[int, bool]]:
    """(stream, for the deaf) of the English pictures; none when there's English text already."""
    out = []
    for s in info["streams"]:
        lang, title = _tags(s)
        flags = s.get("disposition") or {}
        if s["codec_type"] != "subtitle" or lang not in ENGLISH or flags.get("forced") or PARTIAL.search(title):
            continue
        if s.get("codec_name") in TEXT:
            return []
        if s.get("codec_name") == "hdmv_pgs_subtitle":
            out.append((s["index"], bool(flags.get("hearing_impaired") or SDH.search(title))))
    return out


def complete(tracks: list[tuple[bool, list]]) -> list:
    """The cues of the best track: the plain one, unless it only has a few lines (signs, another
    language's dialogue), which discs don't always say."""
    most = max(len(found) for _, found in tracks)
    return min((t for t in tracks if len(t[1]) >= most / 2), key=lambda t: t[0])[1]


def _beside(path: str) -> str:
    return os.path.splitext(path)[0] + ".en.srt"


def _has_english(path: str) -> bool:
    stem = os.path.splitext(os.path.basename(path))[0] + "."
    for name in os.listdir(os.path.dirname(path)):
        if name.startswith(stem) and name.lower().endswith((".srt", ".ass", ".ssa", ".vtt")):
            marks = name[len(stem):].lower().split(".")[:-1]
            if any(m in (*ENGLISH, "english") for m in marks) and "forced" not in marks:
                return True
    return False


def make(path: str) -> str | None:
    """The .en.srt made for a video, or None when it has no use for one."""
    streams = wanted(probe(path))
    if not streams:
        return None
    with tempfile.TemporaryDirectory() as folder:
        sups = [(sdh, os.path.join(folder, f"{index}.sup")) for index, sdh in streams]
        args = [a for (index, _), (_, sup) in zip(streams, sups) for a in ("-map", f"0:{index}", "-c", "copy", sup)]
        subprocess.run(["nice", "-n", "15", tool("ffmpeg"), "-v", "error", "-nostdin", "-i", f"file:{path}", *args],
                       check=True, capture_output=True, timeout=7200)
        tracks = []
        for sdh, sup in sups:
            with open(sup, "rb") as f:
                tracks.append((sdh, cues(f.read())))
    found = complete(tracks)
    texts = [tidy(t) for t in read_images([image for _, _, image in found])]
    if not texts or sum(map(bool, texts)) < len(texts) * 0.8:
        raise RuntimeError(f"only {sum(map(bool, texts))} of {len(texts)} subtitles could be read")
    target = _beside(path)
    part = os.path.join(os.path.dirname(target), f".{os.path.basename(target)}.part")
    with open(part, "w", encoding="utf-8") as f:
        f.write(srt([(a, b, text) for (a, b, _), text in zip(found, texts)]))
    os.chmod(part, os.stat(path).st_mode & 0o777)
    os.replace(part, target)
    return target


def _ours_file() -> str:
    return os.path.join(DATA, "subtitles.json")


def _load() -> dict:
    """Video → [size, mtime] when it was looked at, and whether its .en.srt is ours."""
    try:
        with open(_ours_file()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save(seen: dict) -> None:
    tmp = _ours_file() + ".tmp"
    with open(tmp, "w") as f:
        json.dump(seen, f, indent=2)
    os.replace(tmp, _ours_file())


def look(made, failed: dict) -> None:
    """One pass over the library."""
    seen, present = _load(), set()
    before = json.dumps(seen)
    for kind in ("movies", "series"):
        for root, _, files in os.walk(library(kind)):
            for name in sorted(files):
                path = os.path.join(root, name)
                if name.startswith(".") or not name.lower().endswith(".mkv"):
                    continue
                try:
                    st = os.stat(path)
                    present.add(path)
                    if time.time() - max(st.st_mtime, st.st_ctime) < SETTLED:
                        continue
                    now = [st.st_size, int(st.st_mtime)]
                    old = seen.get(path)
                    if failed.get(path) == now or old and old["file"] == now:
                        continue
                    failed[path] = now
                    if old and old["ours"] and os.path.exists(_beside(path)):
                        os.remove(_beside(path))  # it was timed for the file this one replaced
                    target = None
                    if not _has_english(path):
                        started = time.time()
                        target = make(path)
                        if target:
                            log(f"subtitles: {target} ready in {time.time() - started:.0f} s")
                    seen[path] = {"file": now, "ours": bool(target)}
                    failed.pop(path, None)
                    _save(seen)
                    if target:
                        made(path)
                except Exception as e:
                    log(f"subtitles: {path} stays without English text: {e}")
    if STORAGE and os.path.isdir(library("movies")):
        seen = {p: v for p, v in seen.items() if p in present}
    if json.dumps(seen) != before:
        _save(seen)


def forever(made) -> None:
    """Watches the library in the background; `made(video)` tells Jellyfin."""
    def loop():
        failed: dict = {}  # not tried again until the file changes or the module restarts
        while True:
            try:
                look(made, failed)
            except Exception as e:
                log(f"subtitles: {e}")
            time.sleep(EVERY)
    if STORAGE:
        threading.Thread(target=loop, daemon=True).start()
