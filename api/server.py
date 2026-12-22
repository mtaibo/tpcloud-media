"""Media's own API, behind TPCloud's sign-in at /media/api: what the Media page reads. The gateway
says who's asking (X-TPCloud-User-Id, X-TPCloud-Admin); the apps are reached on 127.0.0.1."""

import json
import os
import shutil
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import PREFIX, STORAGE, api_key, base, log, port, request, secrets  # noqa: E402

KEYS = {k: api_key(v) for k, v in secrets().items()}


def up(app: str) -> bool:
    paths = {
        "jellyfin": ("/System/Info/Public", {}),
        "sonarr": ("/api/v3/system/status", {"X-Api-Key": KEYS.get("sonarr", "")}),
        "radarr": ("/api/v3/system/status", {"X-Api-Key": KEYS.get("radarr", "")}),
        "prowlarr": ("/api/v1/system/status", {"X-Api-Key": KEYS.get("prowlarr", "")}),
        "qbittorrent": ("/api/v2/app/version", {}),
    }
    path, headers = paths[app]
    try:
        request("GET", base(app) + path, headers=headers, timeout=3)
        return True
    except Exception:
        return False


class Handler(BaseHTTPRequestHandler):
    def send(self, status: int, body) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self.headers.get("X-TPCloud-User-Id"):
            return self.send(401, {"detail": "Not signed in"})
        admin = self.headers.get("X-TPCloud-Admin") == "1"
        if self.path == "/api/status":
            apps = ["jellyfin", "sonarr", "radarr", "prowlarr", "qbittorrent"]
            disk = shutil.disk_usage(STORAGE) if STORAGE and os.path.isdir(STORAGE) else None
            return self.send(200, {
                "admin": admin,
                "apps": {a: {"up": up(a), "path": f"{PREFIX}/{a}/" if admin or a == "jellyfin" else None} for a in apps},
                "disk": {"total": disk.total, "free": disk.free} if disk else None,
            })
        self.send(404, {"detail": "Not found"})

    def log_message(self, fmt, *args):
        log(fmt % args)


if __name__ == "__main__":
    log(f"media api on 127.0.0.1:{port('api')}")
    ThreadingHTTPServer(("127.0.0.1", port("api")), Handler).serve_forever()
