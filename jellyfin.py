"""Jellyfin's side of TPCloud's accounts: one Jellyfin user per TPCloud account, made the first time
that person opens Media, with a random password nobody has to know (the Media page signs the
browser in; phones and TVs get a Quick Connect approval or these credentials), admin when they're
admin in TPCloud, hidden from Jellyfin's sign-in screen, and deleted when the account goes.

The mapping lives in <data>/users.json (0600), written only by the API."""

import json
import os
import secrets
import threading
import time
import urllib.parse

from common import DATA, base, log, request
from common import secrets as module_secrets

ADMIN = "tpcloud"
CLIENT = 'MediaBrowser Client="TPCloud Media", Device="TPCloud", DeviceId="tpcloud-media-{who}", Version="1.0"'
_lock = threading.RLock()
_admin = {"token": None}


def call(method: str, path: str, body=None, token: str | None = None, who: str = "api"):
    auth = CLIENT.format(who=who) + (f', Token="{token}"' if token else "")
    return request(method, f"{base('jellyfin')}{path}", body, headers={"Authorization": auth})


def sign_in(name: str, password: str, who: str) -> dict:
    return call("POST", "/Users/AuthenticateByName", {"Username": name, "Pw": password}, who=who)


def admin_token() -> str:
    with _lock:
        if _admin["token"]:
            try:
                call("GET", "/System/Info", token=_admin["token"])
                return _admin["token"]
            except Exception:
                pass
        _admin["token"] = sign_in(ADMIN, module_secrets()["jellyfin"], "admin")["AccessToken"]
        return _admin["token"]


def _users_file() -> str:
    return os.path.join(DATA, "users.json")


def load() -> dict:
    try:
        with open(_users_file()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save(users: dict) -> None:
    tmp = _users_file() + ".tmp"
    with open(tmp, "w") as f:
        json.dump(users, f, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, _users_file())


def _clean_name(account: dict) -> str:
    name = (account.get("display_name") or account["email"].split("@")[0]).strip()
    name = "".join(c for c in name if c.isalnum() or c in " .-_'")[:40].strip()
    return name or f"user{account['id']}"


def _set_policy(jf_id: str, admin: bool) -> None:
    token = admin_token()
    user = call("GET", f"/Users/{jf_id}", token=token)
    policy = user["Policy"]
    wanted = {"IsAdministrator": admin, "IsHidden": True, "EnableAllFolders": True, "IsDisabled": False}
    if any(policy.get(k) != v for k, v in wanted.items()):
        policy.update(wanted)
        call("POST", f"/Users/{jf_id}/Policy", policy, token=token)


def ensure(account: dict) -> dict:
    """The Jellyfin user of a TPCloud account, made or fixed as needed: {jf_id, name, password}."""
    key = str(account["id"])
    with _lock:
        users = load()
        entry = users.get(key)
        token = admin_token()
        existing = {u["Id"]: u for u in call("GET", "/Users", token=token)}
        if entry and entry["jf_id"] in existing:
            _set_policy(entry["jf_id"], bool(account.get("is_admin")))
            return entry
        taken = {u["Name"].lower() for u in existing.values()}
        name, n = _clean_name(account), 2
        base_name = name
        while name.lower() in taken or name.lower() == ADMIN:
            name, n = f"{base_name} {n}", n + 1
        password = secrets.token_urlsafe(18)
        made = call("POST", "/Users/New", {"Name": name, "Password": password}, token=token)
        entry = {"jf_id": made["Id"], "name": name, "password": password, "email": account["email"]}
        users[key] = entry
        save(users)
        _set_policy(entry["jf_id"], bool(account.get("is_admin")))
        log(f"jellyfin: user {name} for {account['email']}")
        return entry


def session(account: dict) -> dict:
    """A Jellyfin session for that person (token, user and server ids), for the web player."""
    entry = ensure(account)
    answer = sign_in(entry["name"], entry["password"], f"web-{account['id']}")
    return {"token": answer["AccessToken"], "user_id": answer["User"]["Id"], "server_id": answer["ServerId"], "name": entry["name"]}


def quick_connect(account: dict, code: str) -> None:
    """Approves a phone or TV that shows a Quick Connect code, as that person."""
    code = "".join(c for c in code if c.isalnum())[:12]
    if not code:
        raise ValueError("No code")
    me = session(account)
    call("POST", "/QuickConnect/Authorize?" + urllib.parse.urlencode({"code": code, "userId": me["user_id"]}), token=me["token"])


def sync(accounts: list) -> None:
    """Keeps Jellyfin's users in step: admins as in TPCloud, gone when the account is gone."""
    with _lock:
        users = load()
        by_id = {str(a["id"]): a for a in accounts}
        changed = False
        for key, entry in list(users.items()):
            account = by_id.get(key)
            try:
                if account is None:
                    call("DELETE", f"/Users/{entry['jf_id']}", token=admin_token())
                    del users[key]
                    changed = True
                    log(f"jellyfin: removed {entry['name']} (account gone)")
                else:
                    _set_policy(entry["jf_id"], bool(account.get("is_admin")))
            except Exception as e:  # Jellyfin restarting: next round
                log(f"jellyfin: sync of {entry.get('name')}: {e}")
        if changed:
            save(users)


def sync_forever(accounts_fn, every: float = 300) -> None:
    def loop():
        while True:
            time.sleep(every)
            try:
                sync(accounts_fn())
            except Exception as e:
                log(f"jellyfin: sync failed: {e}")
    threading.Thread(target=loop, daemon=True).start()
