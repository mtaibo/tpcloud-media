"""Blu-ray streams (.m2ts, .ts) in the library become .mkv by themselves, without re-encoding.

TV apps can't take them as they are: Jellyfin ends up re-encoding the whole film, which a small
server can't do in 4K. The MKV has the same video, the audio and subtitles the disc had, and an
audio track every TV plays (AC-3, E-AC-3, AAC) as the default one: the film's own English track, made
from the disc's DTS or TrueHD when it's in one of those. The download keeps its own file, so it can go on seeding."""

from __future__ import annotations

import glob
import json
import os
import shutil
import struct
import subprocess
import threading
import time

from common import ARTIFACTS, STORAGE, library, log
from common import downloads as downloads_dir

SOURCES = (".m2ts", ".mts", ".ts")
PLAYS_EVERYWHERE = ("eac3", "ac3", "aac")
PART = ".remux.part"
EVERY = 30  # seconds between looks at the library
SETTLED = 60  # seconds a file must have gone unchanged
SPARE = 5 << 30  # bytes left free on the disk


def tool(name: str) -> str:
    return os.path.join(ARTIFACTS, "ffmpeg", name)


# The disc's playlists: a bare .m2ts doesn't say its tracks' languages, BDMV/PLAYLIST does.

def playlist_languages(data: bytes, clip: str) -> dict[int, str]:
    """PID → language of a clip's tracks, from an .mpls ({} when it isn't about that clip)."""
    if data[:4] != b"MPLS":
        return {}
    at = struct.unpack_from(">I", data, 8)[0]
    items = struct.unpack_from(">H", data, at + 6)[0]
    at += 10
    for _ in range(items):
        end = at + 2 + struct.unpack_from(">H", data, at)[0]
        if data[at + 2:at + 7].decode("ascii", "replace") == clip:
            multi_angle = struct.unpack_from(">H", data, at + 11)[0] & 0x10
            stn = at + 34
            if multi_angle:
                stn += 2 + 10 * (data[stn] - 1)
            video, audio, subtitles = data[stn + 4:stn + 7]
            pos, out = stn + 16, {}
            for _ in range(video + audio + subtitles):
                entry, attrs = pos + 1, pos + 1 + data[pos]
                pid = struct.unpack_from(">H", data, entry + 1)[0] if data[entry] == 1 else None
                coding = data[attrs + 1]
                lang = None
                if coding in (0x03, 0x04, 0x0F, 0x11) or 0x80 <= coding <= 0x86 or coding in (0xA1, 0xA2):
                    lang = data[attrs + 3:attrs + 6]
                elif coding in (0x90, 0x91):
                    lang = data[attrs + 2:attrs + 5]
                elif coding == 0x92:
                    lang = data[attrs + 3:attrs + 6]
                if pid is not None and lang and lang.isalpha():
                    out[pid] = lang.decode("ascii").lower()
                pos = attrs + 1 + data[attrs]
            return out
        at = end
    return {}


def disc_languages(path: str) -> dict[int, str]:
    """The languages of a library file, when its download (the same file, hardlinked) is a disc."""
    me = os.stat(path)
    if me.st_nlink < 2:
        return {}
    for root, _, files in os.walk(downloads_dir("complete")):
        if os.path.basename(root).upper() != "STREAM":
            continue
        for name in files:
            try:
                same = os.path.samestat(me, os.stat(os.path.join(root, name)))
            except OSError:
                continue
            if not same:
                continue
            out: dict[int, str] = {}  # each playlist (one per region) names only some of the tracks
            for mpls in glob.glob(os.path.join(glob.escape(os.path.dirname(root)), "PLAYLIST", "*.mpls")):
                try:
                    with open(mpls, "rb") as f:
                        out.update(playlist_languages(f.read(), os.path.splitext(name)[0]))
                except (OSError, struct.error, IndexError):
                    continue
            return out
    return {}


def probe(path: str) -> dict:
    out = subprocess.run(
        [tool("ffprobe"), "-v", "error", "-analyzeduration", "200M", "-probesize", "1G",
         "-show_format", "-show_streams", "-of", "json", f"file:{path}"],
        check=True, capture_output=True, timeout=600).stdout
    return json.loads(out)


def plan(info: dict, langs: dict[int, str]) -> list[str]:
    """ffmpeg's output options: which tracks, in which order, named and flagged how."""
    streams = info["streams"]
    videos = [s for s in streams if s["codec_type"] == "video" and s.get("width")
              and not (s.get("disposition") or {}).get("attached_pic")]
    if not videos:
        raise ValueError("no video in it")
    # Only the film itself: a disc's second video is Dolby Vision's extra layer.
    video = max(videos, key=lambda s: s["width"] * s["height"])
    audios = [s for s in streams if s["codec_type"] == "audio" and s.get("channels")]
    subs = [s for s in streams if s["codec_type"] == "subtitle"
            and s.get("codec_name") in ("hdmv_pgs_subtitle", "dvb_subtitle", "subrip", "ass")]

    def lang(s: dict) -> str:
        tagged = (s.get("tags") or {}).get("language")
        try:
            return tagged or langs.get(int(s.get("id", "0"), 16), "")
        except ValueError:
            return tagged or ""

    args = ["-map", f"0:{video['index']}", "-c:v", "copy", "-disposition:v:0", "default"]
    # Without a bitrate of its own Jellyfin refuses to copy the video when it has to repackage it.
    try:
        rate = int(info["format"]["bit_rate"]) - sum(int(s.get("bit_rate") or 0) for s in audios)
        if rate > 0:
            args += ["-metadata:s:v:0", f"BPS={rate}"]
    except (KeyError, ValueError):
        pass

    tracks = [(s, None) for s in audios]
    if audios:
        # The first English track is the film's own. A later one that TVs do play isn't a shortcut:
        # discs don't say so, but it may be the narration for blind people (Rocky's AC-3 5.1 is).
        main = next((s for s in audios if lang(s) in ("eng", "en")), audios[0])
        if main["codec_name"] in PLAYS_EVERYWHERE:
            tracks.sort(key=lambda t: t[0] is not main)
        else:
            tracks.insert(0, (main, "ac3"))
    for i, (s, encode) in enumerate(tracks):
        args += ["-map", f"0:{s['index']}"]
        if encode:
            channels = 6 if s["channels"] >= 6 else min(s["channels"], 2)
            args += [f"-c:a:{i}", encode, f"-ac:a:{i}", str(channels), f"-b:a:{i}", "640k" if channels == 6 else "256k"]
        else:  # MKV has no Blu-ray PCM: FLAC, just as lossless
            args += [f"-c:a:{i}", "flac" if s["codec_name"].startswith("pcm_") else "copy"]
        args += [f"-disposition:a:{i}", "default" if i == 0 else "0"]
        if lang(s):
            args += [f"-metadata:s:a:{i}", f"language={lang(s)}"]
    for i, s in enumerate(subs):  # never on by themselves: showing them would re-encode the video
        args += ["-map", f"0:{s['index']}", f"-c:s:{i}", "copy", f"-disposition:s:{i}", "0"]
        if lang(s):
            args += [f"-metadata:s:s:{i}", f"language={lang(s)}"]
    return args


def convert(path: str) -> str:
    """The .mkv that took the file's place."""
    folder, name = os.path.split(path)
    target = os.path.join(folder, os.path.splitext(name)[0] + ".mkv")
    if os.path.exists(target):
        raise FileExistsError(f"{target} is already there")
    before = os.stat(path)
    if shutil.disk_usage(folder).free < before.st_size + SPARE:
        raise OSError("not enough free space")
    info = probe(path)
    part = os.path.join(folder, f".{name}{PART}")
    try:
        done = subprocess.run(
            ["nice", "-n", "15", tool("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
             "-fflags", "+genpts", "-analyzeduration", "200M", "-probesize", "1G", "-i", f"file:{path}",
             *plan(info, disc_languages(path)), "-max_muxing_queue_size", "4096", "-f", "matroska", f"file:{part}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if done.returncode:
            raise RuntimeError(done.stderr.decode(errors="replace").strip()[-400:] or f"ffmpeg ended with {done.returncode}")
        was, now = float(info["format"]["duration"]), float(probe(part)["format"]["duration"])
        if abs(was - now) > max(5, was * 0.005):
            raise RuntimeError(f"it came out {now:.0f} s long instead of {was:.0f} s")
        after = os.stat(path)  # deleted or replaced meanwhile: this one isn't wanted any more
        if (after.st_ino, after.st_size) != (before.st_ino, before.st_size):
            raise RuntimeError("the file changed meanwhile")
        os.chmod(part, before.st_mode & 0o777)
        os.replace(part, target)
        os.remove(path)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return target


def pending() -> list[tuple[str, str]]:
    """(kind, path) of what's waiting in the library, leaving alone what's still being copied."""
    out = []
    for kind in ("movies", "series"):
        for root, _, files in os.walk(library(kind)):
            for name in files:
                path = os.path.join(root, name)
                if name.startswith(".") or not name.lower().endswith(SOURCES):
                    continue
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                # ctime: a hardlinked import keeps the download's old mtime
                if time.time() - max(st.st_mtime, st.st_ctime) > SETTLED:
                    out.append((kind, path))
    return sorted(out)


def forever(converted) -> None:
    """Watches the library in the background; `converted(kind, old, new)` tells the apps."""
    def loop():
        for kind in ("movies", "series"):  # what a restart left halfway
            for root, _, files in os.walk(library(kind)):
                for name in files:
                    if name.endswith(PART):
                        os.remove(os.path.join(root, name))
        failed = {}  # path → size: not tried again until the file changes or the module restarts
        while True:
            for kind, path in pending():
                try:
                    size = os.path.getsize(path)
                    if failed.get(path) == size:
                        continue
                    failed[path] = size
                    log(f"remux: {path} → mkv")
                    started = time.time()
                    target = convert(path)
                    failed.pop(path, None)
                    log(f"remux: {target} ready in {time.time() - started:.0f} s")
                    converted(kind, path, target)
                except Exception as e:
                    log(f"remux: {path} stays as it is: {e}")
            time.sleep(EVERY)
    if STORAGE:
        threading.Thread(target=loop, daemon=True).start()
