"""Library marks (1.9.1): how much of a folder you've watched ("3 of 10 watched"), and files that are New,
the episodes that turned up in your folders lately and haven't been played. Worked out from the files
themselves and Pylon's own history; nothing watches the disk in the background."""
import os
import sys
import time

from .util import is_media

NEW_DAYS = 14             # a file counts as new for this long after it arrives, until it's played
MAX_FOLDER_FILES = 400    # bigger folders aren't counted (a slow network drive stays quick to browse)


def arrived(path: str) -> float:
    """When the file came to this computer: on Windows the later of its modified and created times, so a
    copied episode with an old date still counts as new; elsewhere when it was last modified (there the
    "changed" time also moves when a file is renamed)."""
    try:
        st = os.stat(path)
    except OSError:
        return 0.0
    return _arrived(st)


def _arrived(st) -> float:
    if sys.platform == "win32":
        return max(st.st_mtime, getattr(st, "st_birthtime", 0.0) or st.st_ctime)
    return st.st_mtime


def is_new(path: str, positions: dict, plays: dict, now: float | None = None) -> bool:
    if path in positions or path in plays:
        return False
    return (now or time.time()) - arrived(path) < NEW_DAYS * 86400


def folder_summary(folder: str, positions: dict, plays: dict) -> tuple[int, int, int]:
    """(watched, files, new) for the media files right inside a folder; (0, 0, 0) if it's too big to count."""
    # One directory read: on Windows the listing already carries each file's times, so a big or network
    # folder costs no extra disk trips per file.
    try:
        with os.scandir(folder) as it:
            entries = [e for e in it if is_media(e.name) and e.is_file()]
    except OSError:
        return 0, 0, 0
    if not entries or len(entries) > MAX_FOLDER_FILES:
        return 0, 0, 0
    now = time.time()
    watched = new = 0
    for e in entries:
        f = os.path.join(folder, e.name)
        if positions.get(f, {}).get("watched"):
            watched += 1
        if f not in positions and f not in plays:
            try:
                new += now - _arrived(e.stat()) < NEW_DAYS * 86400
            except OSError:
                pass
    return watched, len(entries), new


def folder_note(watched: int, total: int, new: int) -> str:
    parts = []
    if total and watched:
        parts.append("all watched" if watched == total else f"{watched} of {total} watched")
    if new:
        parts.append(f"{new} new")
    return "   " + "  ·  ".join(parts) if parts else ""
