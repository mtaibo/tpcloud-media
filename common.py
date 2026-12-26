"""What run.py, setup.py and the API share: where things are, the apps' ports and keys, and small
HTTP helpers. Standard library only: the module runs on TPCloud's own Python."""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

PREFIX = os.environ.get("TPCLOUD_PREFIX", "/media")
DATA = os.environ.get("TPCLOUD_DATA", "")
CODE = os.environ.get("TPCLOUD_CODE", os.path.dirname(os.path.abspath(__file__)))
ARTIFACTS = os.path.join(CODE, "artifacts")
STORAGE = os.environ.get("TPCLOUD_STORAGE_MEDIA", "")
# On the files disk: what is big and can be thrown away (a film being played takes many GB).
CACHE = os.environ.get("TPCLOUD_STORAGE_CACHE", "")
AUTH_URL = os.environ.get("TPCLOUD_AUTH_URL", "http://127.0.0.1:8401")
MODULE_KEY = os.environ.get("TPCLOUD_MODULE_KEY", "")
APPS = ("jellyfin", "sonarr", "radarr", "prowlarr", "qbittorrent", "api")


def port(app: str) -> int:
    return int(os.environ[f"TPCLOUD_PORT_{app.upper()}"])


def base(app: str) -> str:
    """Where an app answers on 127.0.0.1, its URL base included (qBittorrent has none)."""
    path = "" if app == "qbittorrent" else f"{PREFIX}/{app}"
    return f"http://127.0.0.1:{port(app)}{path}"


def secrets() -> dict:
    out = {}
    for pair in os.environ.get("MEDIA_SECRETS", "").split(","):
        if "=" in pair:
            k, v = pair.split("=", 1)
            out[k] = v
    return out


def api_key(secret: str) -> str:
    """The *arr want a 32-character hex key; TPCloud's secrets are longer."""
    return secret[:32]


def library(kind: str) -> str:
    return os.path.join(STORAGE, "library", kind)


def downloads(kind: str) -> str:
    return os.path.join(STORAGE, "downloads", kind)


# Held from reading state.json to writing it back.
STATE_LOCK = threading.RLock()


def state_file() -> str:
    return os.path.join(DATA, "state.json")


def read_state() -> dict:
    try:
        with open(state_file()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def write_state(state: dict) -> None:
    tmp = state_file() + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, state_file())


class HTTPError(Exception):
    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}: {body[:300]}")
        self.status = status
        self.body = body


def request(method: str, url: str, body=None, headers: dict | None = None, form: dict | None = None, timeout: float = 30):
    """JSON in, JSON (or text) out."""
    data = None
    hdrs = dict(headers or {})
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        hdrs.setdefault("Content-Type", "application/x-www-form-urlencoded")
    elif body is not None:
        data = json.dumps(body).encode()
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode() if r.length != 0 else ""
    except urllib.error.HTTPError as e:
        raise HTTPError(e.code, e.read().decode(errors="replace")) from None
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def wait_for(url: str, headers: dict | None = None, timeout: float = 600) -> None:
    """Until the app answers (a first start of Jellyfin migrates its database for a while)."""
    started = time.time()
    deadline = started + timeout
    last, told = None, started
    while time.time() < deadline:
        try:
            request("GET", url, headers=headers, timeout=5)
            return
        except (OSError, HTTPError) as e:  # not up yet
            last = e
            if time.time() - told > 30:
                log(f"still waiting for {url} ({e})")
                told = time.time()
            time.sleep(2)
    raise TimeoutError(f"{url} didn't answer in {timeout:.0f} s ({last})")


def accounts() -> list:
    """TPCloud's accounts, read from auth with this module's key."""
    return request("GET", f"{AUTH_URL}/auth/modules/users", headers={"X-TPCloud-Module-Key": MODULE_KEY})["users"]


def log(*parts) -> None:
    print(*parts, flush=True)
