import re
from urllib.parse import urlparse, parse_qs

_HMS = re.compile(r"^(\d{1,2}):([0-5]\d):([0-5]\d)$")
_YT_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")


def hms_to_seconds(value: str) -> int:
    m = _HMS.match(value.strip())
    if not m:
        raise ValueError(f"Format waktu tidak valid: {value!r} (gunakan HH:MM:SS)")
    h, mi, s = (int(x) for x in m.groups())
    return h * 3600 + mi * 60 + s


def seconds_to_hms(total: int) -> str:
    if total < 0:
        raise ValueError("Detik tidak boleh negatif")
    return f"{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}"


def extract_video_id(url: str) -> str | None:
    """Return the video id for YouTube watch, youtu.be, or shorts URLs; else None."""
    try:
        u = urlparse(url.strip())
    except ValueError:
        return None
    if u.scheme not in ("http", "https"):
        return None
    host = (u.hostname or "").lower()
    vid = None
    if host == "youtu.be":
        vid = u.path.lstrip("/").split("/")[0]
    elif host in ("youtube.com", "www.youtube.com", "m.youtube.com"):
        if u.path == "/watch":
            vid = (parse_qs(u.query).get("v") or [None])[0]
        elif u.path.startswith("/shorts/"):
            parts = u.path.split("/")
            vid = parts[2] if len(parts) > 2 else None
    return vid if vid and _YT_ID.match(vid) else None
