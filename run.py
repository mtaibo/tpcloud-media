"""Starts one of the apps: writes the settings TPCloud owns into its own config (127.0.0.1, its
port, its URL base under /media, sign-in left to TPCloud, a fixed API key, no self-updates) and
then becomes the app. Run by TPCloud's supervisor as the module's user:

    python3 run.py jellyfin|sonarr|radarr|prowlarr|qbittorrent
"""

import configparser
import ctypes.util
import glob
import os
import shutil
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import ARTIFACTS, CACHE, DATA, PREFIX, api_key, log, port  # noqa: E402


def app_env() -> dict:
    env = dict(os.environ)
    env["TMPDIR"] = os.path.join(DATA, "tmp")
    os.makedirs(env["TMPDIR"], exist_ok=True)
    # .NET wants ICU; where the system has none, it runs without (only sorting/cases are plainer).
    if not ctypes.util.find_library("icuuc"):
        env["DOTNET_SYSTEM_GLOBALIZATION_INVARIANT"] = "1"
    return env


def set_xml(path: str, root_tag: str, values: dict) -> None:
    """Sets elements of a flat XML settings file, keeping everything else the app wrote."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        tree = ET.parse(path)
        root = tree.getroot()
    except (OSError, ET.ParseError):
        root = ET.Element(root_tag)
        tree = ET.ElementTree(root)
    for key, value in values.items():
        el = root.find(key)
        if el is None:
            el = ET.SubElement(root, key)
        if isinstance(value, list):
            for child in list(el):
                el.remove(child)
            for item in value:
                ET.SubElement(el, "string").text = item
        else:
            el.text = value
    tree.write(path, encoding="utf-8", xml_declaration=True)


def jellyfin() -> None:
    home = os.path.join(DATA, "jellyfin")
    config = os.path.join(home, "config")
    set_xml(os.path.join(config, "network.xml"), "NetworkConfiguration", {
        "BaseUrl": f"{PREFIX}/jellyfin",
        "InternalHttpPort": str(port("jellyfin")),
        "EnableHttps": "false",
        "LocalNetworkAddresses": ["127.0.0.1"],
        "KnownProxies": ["127.0.0.1"],
        "EnableIPv6": "false",
        "EnableRemoteAccess": "true",
        "EnableUPnP": "false",
        "AutoDiscovery": "false",
    })
    if CACHE:
        # A film's segments can take as much as the film: on the files disk, not on the system's
        # (often an SD card). Jellyfin empties this folder when it starts, so it's only for this.
        set_xml(os.path.join(config, "encoding.xml"), "EncodingOptions", {
            "TranscodingTempPath": os.path.join(CACHE, "transcodes"),
        })
        shutil.rmtree(os.path.join(home, "cache", "transcodes"), ignore_errors=True)
    app = os.path.join(ARTIFACTS, "jellyfin")
    args = [
        os.path.join(app, "jellyfin"),
        "--datadir", os.path.join(home, "data"),
        "--configdir", config,
        "--cachedir", os.path.join(home, "cache"),
        "--logdir", os.path.join(home, "log"),
        "--webdir", os.path.join(app, "jellyfin-web"),
        "--ffmpeg", os.path.join(ARTIFACTS, "ffmpeg", "ffmpeg"),
    ]
    env = app_env()
    # Skia (its images) needs fontconfig and freetype (and what they need), which a server often
    # lacks: the module brings Debian's (bookworm, so older systems can use them too), for Jellyfin
    # alone.
    libs = sorted(d for pkg in ("fontconfig", "freetype", "expat", "png", "brotli")
                  for d in glob.glob(os.path.join(ARTIFACTS, pkg, "usr", "lib", "*-linux-gnu")) + glob.glob(os.path.join(ARTIFACTS, pkg, "lib", "*-linux-gnu")))
    if libs:
        env["LD_LIBRARY_PATH"] = ":".join(libs + [p for p in env.get("LD_LIBRARY_PATH", "").split(":") if p])
    os.execve(args[0], args, env)


def arr(name: str, binary: str) -> None:
    home = os.path.join(DATA, name)
    set_xml(os.path.join(home, "config.xml"), "Config", {
        "BindAddress": "127.0.0.1",
        "Port": str(port(name)),
        "UrlBase": f"{PREFIX}/{name}",
        "ApiKey": api_key(os.environ["MEDIA_KEY"]),
        # TPCloud signs people in (admins only) before anything reaches it.
        "AuthenticationMethod": "External",
        "AuthenticationRequired": "DisabledForLocalAddresses",
        "UpdateMechanism": "External",
        "LaunchBrowser": "False",
        "AnalyticsEnabled": "False",
        "InstanceName": name.capitalize(),
    })
    args = [os.path.join(ARTIFACTS, name, binary), "-nobrowser", f"-data={home}"]
    env = app_env()
    # They read files' length with ffprobe (to tell samples from the real thing): Jellyfin's.
    env["PATH"] = os.path.join(ARTIFACTS, "ffmpeg") + ":" + env.get("PATH", "")
    os.execve(args[0], args, env)


def qbittorrent() -> None:
    profile = os.path.join(DATA, "qbittorrent")
    path = os.path.join(profile, "qBittorrent", "config", "qBittorrent.conf")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conf = configparser.RawConfigParser(strict=False)
    conf.optionxform = str  # its keys are case-sensitive
    conf.read(path)
    wanted = {
        "LegalNotice": {"Accepted": "true"},
        # Only the gateway reaches it (127.0.0.1), and only admins get through the gateway.
        "WebUI": {"Address": "127.0.0.1", "Port": str(port("qbittorrent")), "LocalHostAuth": "false", "HostHeaderValidation": "false"},
        "Preferences": {"WebUI\\Address": "127.0.0.1", "WebUI\\Port": str(port("qbittorrent")), "WebUI\\LocalHostAuth": "false", "WebUI\\HostHeaderValidation": "false"},
    }
    for section, values in wanted.items():
        if not conf.has_section(section):
            conf.add_section(section)
        for k, v in values.items():
            conf.set(section, k, v)
    with open(path, "w") as f:
        conf.write(f, space_around_delimiters=False)
    args = [
        os.path.join(ARTIFACTS, "qbittorrent", "qbittorrent"),
        f"--profile={profile}",
        f"--webui-port={port('qbittorrent')}",
        "--confirm-legal-notice",
    ]
    os.execve(args[0], args, app_env())


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else ""
    log(f"media: starting {which}")
    if which == "jellyfin":
        jellyfin()
    elif which in ("sonarr", "radarr", "prowlarr"):
        arr(which, which.capitalize())
    elif which == "qbittorrent":
        qbittorrent()
    else:
        sys.exit(f"run.py: unknown app {which!r}")
