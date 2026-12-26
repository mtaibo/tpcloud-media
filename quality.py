"""Which quality films are asked for in: 4K when there is one, 1080p while there isn't, or 1080p only
(Settings). Radarr's own profiles never replace a file they already have, so 4K gets one of its own."""

from __future__ import annotations

from common import STATE_LOCK, log, read_state, write_state

PROFILE_4K = "TPMedia 4K"
CHOICES = ("4k", "1080p")
# Per film: disc copies in 4K go over 60 GB.
MAX_FILM_MB = 30 * 1024
# Radarr's quality ids. No remuxes: they're the disc whole.
IDS_1080P = (9, 3, 15, 7)  # HDTV, WEBDL, WEBRip, Bluray
IDS_2160P = (16, 18, 17, 19)
# Radarr numbers a profile's groups from 1000; its schema already uses the first ones.
GROUP_1080P, GROUP_2160P = 1100, 1101


def films() -> str:
    choice = (read_state().get("quality") or {}).get("films")
    return choice if choice in CHOICES else CHOICES[0]


def public_config() -> dict:
    return {"films": films()}


def save_config(updates: dict) -> dict:
    choice = updates.get("films")
    if choice not in CHOICES:
        raise ValueError("films is 4k or 1080p")
    with STATE_LOCK:
        state = read_state()
        state["quality"] = {**(state.get("quality") or {}), "films": choice}
        write_state(state)
    return public_config()


def profile_id(profiles: list, app: str) -> int:
    """The profile for something new. Series stay in 1080p: a season in 4K takes hundreds of GB."""
    names = ("HD-1080p", "HD - 720p/1080p", "HD-720p")
    if app == "radarr" and films() == "4k":
        names = (PROFILE_4K, *names)
    for name in names:
        found = next((p["id"] for p in profiles if p["name"] == name), None)
        if found:
            return found
    return profiles[0]["id"]


def ensure(arr) -> None:
    """Radarr's 4K profile and its size limit, made once: what's changed in Radarr later is kept."""
    if any(p["name"] == PROFILE_4K for p in arr("radarr", "GET", "/qualityprofile")):
        return
    limits = arr("radarr", "GET", "/config/indexer")
    if not limits.get("maximumSize"):
        limits["maximumSize"] = MAX_FILM_MB
        arr("radarr", "PUT", f"/config/indexer/{limits['id']}", limits)

    profile = arr("radarr", "GET", "/qualityprofile/schema")
    single = {}
    for item in profile["items"]:
        for q in item["items"] or [item]:
            single[q["quality"]["id"]] = {"quality": q["quality"], "items": [], "allowed": False}
    grouped = {*IDS_1080P, *IDS_2160P}

    def group(ident: int, name: str, ids: tuple) -> dict:
        return {"id": ident, "name": name, "allowed": True, "items": [{**single[i], "allowed": True} for i in ids]}

    # From worst to best; a group's qualities count as equal, so a film in 4K isn't downloaded twice.
    profile.update(
        name=PROFILE_4K,
        upgradeAllowed=True,
        cutoff=GROUP_2160P,
        items=[*(v for k, v in single.items() if k not in grouped),
               group(GROUP_1080P, "1080p", IDS_1080P), group(GROUP_2160P, "4K", IDS_2160P)],
    )
    arr("radarr", "POST", "/qualityprofile", profile)
    log(f"radarr: films in 4K when there is one, up to {MAX_FILM_MB // 1024} GB")
