import logging
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import httpx

log = logging.getLogger("clipinmoy")

RSS_URL = "https://trends.google.com/trending/rss?geo=ID"
MAX_KEYWORDS = 10
FRESHNESS_WARNING = "Data tren berumur lebih dari 2 hari. Periksa ulang sebelum memakai."
TRENDS_NOTE = "Google Trends RSS tidak tersedia saat ini"
SOURCE_NOTE = (
    "Sumber: Google Trends (pencarian populer Indonesia). Bukan tren TikTok atau Reels. "
    "Cari video di YouTube sendiri lalu tempel linknya."
)


def fetch_keywords() -> tuple[list[dict], str | None, str | None]:
    """Returns (keywords, freshness_warning, trends_note). Never raises."""
    try:
        resp = httpx.get(RSS_URL, timeout=10, follow_redirects=True)
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code}")
        root = ET.fromstring(resp.text)
        items = []
        newest: datetime | None = None
        for it in root.iter("item"):
            title = (it.findtext("title") or "").strip()
            if not title:
                continue
            pub = (it.findtext("pubDate") or "").strip()
            try:
                dt = parsedate_to_datetime(pub)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                newest = dt if newest is None or dt > newest else newest
            except (TypeError, ValueError):
                pass
            items.append({"keyword": title, "published": pub, "link": (it.findtext("link") or "").strip()})
            if len(items) >= MAX_KEYWORDS:
                break
        if not items:
            raise RuntimeError("no items")
    except Exception as exc:  # noqa: BLE001
        log.warning("Google Trends RSS unavailable: %s", type(exc).__name__)
        return [], None, TRENDS_NOTE
    warning = None
    if newest is not None and datetime.now(timezone.utc) - newest > timedelta(days=2):
        warning = FRESHNESS_WARNING
    return items, warning, None


def get_trends() -> dict:
    keywords, warning, note = fetch_keywords()
    return {
        "region": "ID",
        "keywords": keywords,
        "freshness_warning": warning,
        "trends_note": note,
        "source_note": SOURCE_NOTE,
    }
