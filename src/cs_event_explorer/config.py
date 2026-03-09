"""Load config from environment."""
import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

load_dotenv()

# PostgreSQL (optional for Phase 2 — used to skip already-processed demos)
POSTGRES_URL = os.getenv("POSTGRES_URL", "").strip()

# ClickHouse (used from Phase 5 onward)
CLICKHOUSE_HOST = os.getenv("CLICKHOUSE_HOST", "localhost")
CLICKHOUSE_PORT = int(os.getenv("CLICKHOUSE_PORT", "8123"))
CLICKHOUSE_DATABASE = os.getenv("CLICKHOUSE_DATABASE", "default")

# Temp dir for downloads (create if missing)
DEFAULT_DOWNLOAD_DIR = Path(__file__).resolve().parents[2] / "tmp" / "demos"
DOWNLOAD_DIR = Path(os.getenv("DOWNLOAD_DIR", str(DEFAULT_DOWNLOAD_DIR)))

# Rate limiting (seconds between HLTV requests)
HLTV_DELAY_SECONDS = float(os.getenv("HLTV_DELAY_SECONDS", "1.0"))

# User-Agent for HLTV (avoid 403 — must look like a real browser; match your DevTools)
HLTV_USER_AGENT = os.getenv(
    "HLTV_USER_AGENT",
    "Mozilla/5.0 (Linux; Android 6.0; Nexus 5 Build/MRA58N) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Mobile Safari/537.36",
)

# Optional: Cookie header from browser (copy from DevTools → Network → request headers).
# HLTV uses Cloudflare; you need cf_clearance (and often __cf_bm) from a successful browser load.
HLTV_COOKIE = os.getenv("HLTV_COOKIE", "").strip()

# Accept string that matches Chrome on results page
HLTV_ACCEPT_HTML = (
    "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,"
    "application/signed-exchange;v=b3;q=0.7"
)


def hltv_headers(
    accept: Optional[str] = None,
    referer: str = "https://www.hltv.org/results",
    sec_fetch_site: str = "same-origin",
) -> dict:
    """Headers that match a real browser request to HLTV (Cloudflare often 403s without cookie)."""
    if accept is None:
        accept = HLTV_ACCEPT_HTML
    dest = "document" if "text/html" in accept else "empty"
    h = {
        "User-Agent": HLTV_USER_AGENT,
        "Accept": accept,
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate, br, zstd",
        "Referer": referer,
        "Origin": "https://www.hltv.org",
        "Connection": "keep-alive",
        "Upgrade-Insecure-Requests": "1",
        "Sec-Fetch-Dest": dest,
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": sec_fetch_site,
        "Sec-Fetch-User": "?1",
        "Sec-Ch-Ua": '"Not:A-Brand";v="99", "Google Chrome";v="145", "Chromium";v="145"',
        "Sec-Ch-Ua-Mobile": "?1",
        "Sec-Ch-Ua-Platform": '"Android"',
        "Cache-Control": "max-age=0",
        "Priority": "u=0, i",
    }
    if HLTV_COOKIE:
        h["Cookie"] = HLTV_COOKIE
    return h
