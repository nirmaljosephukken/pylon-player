"""Dailymotion links (#102), without yt-dlp: Pylon asks Dailymotion's own player for the video's HLS
address (the same JSON its web player reads), then VLC plays that like any other stream. Watch pages,
dai.ly short links and embedded players (geo.dailymotion.com/player/...?video=...) all work. It is an
ordinary outgoing HTTPS request, so no firewall prompt, and nothing else is sent."""
import json
import re
from urllib.parse import parse_qs, urlparse

METADATA_URL = "https://www.dailymotion.com/player/metadata/video/{id}"
_ID = r"(x[0-9a-z]{4,12})"
_PATTERNS = (
    re.compile(r"^(?:www\.)?dai\.ly$"),
    re.compile(r"^(?:[a-z0-9-]+\.)?dailymotion\.com$"),
)


class DailymotionError(Exception):
    """Why a Dailymotion video can't be played, in words for a message."""


def is_dailymotion(url: str) -> bool:
    try:
        host = (urlparse(url.strip()).hostname or "").lower()
    except ValueError:
        return False
    return any(p.match(host) for p in _PATTERNS)


def video_id(url: str) -> str:
    """The video's id (x8abc12) from any kind of Dailymotion link, or ""."""
    try:
        u = urlparse(url.strip())
    except ValueError:
        return ""
    host = (u.hostname or "").lower()
    if not any(p.match(host) for p in _PATTERNS):
        return ""
    q = parse_qs(u.query)
    for key in ("video", "videoId"):                    # embedded players: .../player/abc.html?video=x8abc
        for v in q.get(key, ()):
            m = re.fullmatch(_ID, v.strip(), re.I)
            if m:
                return m.group(1).lower()
    path = u.path or ""
    if host.endswith("dai.ly"):
        m = re.match(r"^/" + _ID, path, re.I)
    else:
        m = re.search(r"/(?:embed/)?video/" + _ID, path, re.I)
    return m.group(1).lower() if m else ""


def stream_from_metadata(meta: dict) -> tuple[str, str]:
    """(HLS address, title) from the player's metadata JSON. Raises DailymotionError with the reason
    Dailymotion gives (private, removed, not in your country...)."""
    err = meta.get("error")
    if err:
        msg = (err.get("title") or err.get("message") or "Dailymotion won't play this video") if isinstance(err, dict) \
            else str(err)
        raise DailymotionError(re.sub(r"<[^>]+>", "", msg).strip())
    if meta.get("is_password_protected"):
        raise DailymotionError("This video has a password")
    qualities = meta.get("qualities") or {}
    for key in ("auto", *sorted((k for k in qualities if k != "auto"), key=lambda k: -int(k) if k.isdigit() else 0)):
        for q in qualities.get(key) or ():
            url = q.get("url") or ""
            if url.startswith("https://") and ("mpegurl" in (q.get("type") or "").lower() or ".m3u8" in url):
                return url, (meta.get("title") or "").strip()
    raise DailymotionError("Dailymotion didn't give an address for this video")


def subtitles_from_metadata(meta: dict) -> list[tuple[str, str]]:
    """[(label, url)] of the subtitles Dailymotion has for the video (often made automatically)."""
    out = []
    data = ((meta.get("subtitles") or {}).get("data") or {})
    if isinstance(data, dict):
        for lang, d in data.items():
            urls = (d or {}).get("urls") or []
            if urls and str(urls[0]).startswith("https://"):
                out.append(((d.get("label") or lang), urls[0]))
    return out


def resolve(url: str, fetch) -> tuple[str, str, list]:
    """(HLS address, title, subtitles) for a Dailymotion link. fetch(url) -> text (updates.fetch_text)."""
    vid = video_id(url)
    if not vid:
        raise DailymotionError("This Dailymotion link doesn't name a video")
    try:
        meta = json.loads(fetch(METADATA_URL.format(id=vid)))
    except DailymotionError:
        raise
    except ValueError:
        raise DailymotionError("Dailymotion sent something Pylon couldn't read")
    except Exception:
        raise DailymotionError("Couldn't reach Dailymotion")
    if not isinstance(meta, dict):
        raise DailymotionError("Dailymotion sent something Pylon couldn't read")
    stream, title = stream_from_metadata(meta)
    return stream, title, subtitles_from_metadata(meta)
