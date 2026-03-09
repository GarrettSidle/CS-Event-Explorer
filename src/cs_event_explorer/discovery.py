"""HLTV demo discovery: fetch demo IDs from event pages or global results (results?offset=N)."""
import logging
import re
import time
from typing import Any, Optional, Union

from bs4 import BeautifulSoup

from .config import HLTV_DELAY_SECONDS
from .http_client import session as _session

logger = logging.getLogger(__name__)

# Results page: all matches, paginated by offset 0, 100, 200, ... (primary source for downloads)
RESULTS_OFFSET_BASE = "https://www.hltv.org/results?offset={offset}"
RESULTS_OFFSET_STEP = 100

# Event demos page (classic HLTV URL; may still work for some events)
EVENT_DEMOS_BASE = "https://www.hltv.org/?pageid=28&eventid={event_id}&offset={offset}"
# Results page: list of matches for an event (we can scrape match IDs then get demo from match page)
RESULTS_BASE = "https://www.hltv.org/results?event={event_id}&offset={offset}"
# Match page: contains link to download demo (demoid or /download/demo/ID)
MATCH_PAGE_BASE = "https://www.hltv.org/matches/{match_id}/"
# Demo download URLs to try
DOWNLOAD_DEMO_URL = "https://www.hltv.org/download/demo/{demo_id}"
DOWNLOAD_PHP_URL = "https://www.hltv.org/interfaces/download.php?demoid={demo_id}"

# Match links on results: full href e.g. /matches/2391127/astralis-vs-faze-esl-pro-league-season-23-stage-2
MATCH_LINK_RE = re.compile(r"/matches/(\d+)/")
# Demo ID: from data-demo-link="/download/demo/105453" on match page
DATA_DEMO_LINK_RE = re.compile(r'data-demo-link=["\']/download/demo/(\d+)["\']')
# Fallback: demoid= or /download/demo/N in HTML
DEMOID_PARAM_RE = re.compile(r"[?&]demoid=(\d+)")
DEMOID_PATH_RE = re.compile(r"/download/demo/(\d+)")

HLTV_BASE = "https://www.hltv.org"


def _get(session: Any, url: str) -> Optional[Any]:
    logger.debug("GET %s", url)
    try:
        r = session.get(url, timeout=30)
        r.raise_for_status()
        return r
    except Exception as e:
        logger.warning("Request failed: %s", e)
        return None


def get_demo_ids_from_event_page(session: Any, event_id: int) -> list[int]:
    """Scrape the classic event demos page (pageid=28) for demo IDs. Handles pagination (25 per page)."""
    demo_ids: list[int] = []
    offset = 0
    page_num = 0
    while True:
        url = EVENT_DEMOS_BASE.format(event_id=event_id, offset=offset)
        logger.info("Fetching event demos page: event_id=%s offset=%s (page %s)", event_id, offset, page_num + 1)
        r = _get(session, url)
        if r is None:
            break
        html = r.text
        # Look for links containing demoid= (old format) or /download/demo/N
        found = set()
        for m in DEMOID_PARAM_RE.finditer(html):
            found.add(int(m.group(1)))
        for m in DEMOID_PATH_RE.finditer(html):
            found.add(int(m.group(1)))
        # Also check href attributes
        soup = BeautifulSoup(html, "html.parser")
        for a in soup.find_all("a", href=True):
            href = a["href"]
            for m in DEMOID_PARAM_RE.finditer(href):
                found.add(int(m.group(1)))
            for m in DEMOID_PATH_RE.finditer(href):
                found.add(int(m.group(1)))
        batch = sorted(found)
        if not batch:
            logger.info("No demo IDs found on this page (offset=%s). Stopping.", offset)
            break
        for did in batch:
            if did not in demo_ids:
                demo_ids.append(did)
        logger.info("Found %s demo ID(s) on page (total so far: %s)", len(batch), len(demo_ids))
        if len(batch) < 25:
            break
        offset += 25
        page_num += 1
        time.sleep(HLTV_DELAY_SECONDS)
    return demo_ids


def get_match_links_from_results_page(session: Any, offset: int) -> list[tuple[int, str]]:
    """
    Fetch one results page (always 100 matches). Return list of (match_id, match_url)
    where match_url is the full path e.g. /matches/2391127/astralis-vs-faze-esl-pro-league-season-23-stage-2.
    """
    url = RESULTS_OFFSET_BASE.format(offset=offset)
    logger.info("Fetching results page: offset=%s (%s)", offset, url)
    r = _get(session, url)
    if r is None:
        return []
    soup = BeautifulSoup(r.text, "html.parser")
    links: list[tuple[int, str]] = []
    seen: set[int] = set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href.startswith("/matches/"):
            continue
        m = MATCH_LINK_RE.match(href)
        if not m:
            continue
        mid = int(m.group(1))
        if len(href) <= len(f"/matches/{mid}/"):
            continue
        if mid not in seen:
            seen.add(mid)
            links.append((mid, href))
    logger.info("Found %s match link(s) on results page offset=%s", len(links), offset)
    return links


def get_demo_id_from_match_page(session: Any, match_url_or_id: Union[str, int]) -> Optional[int]:
    """
    Fetch match page and extract demo ID from data-demo-link="/download/demo/105453".
    match_url_or_id: full path (e.g. /matches/2391127/astralis-vs-faze-...) or match_id int (builds /matches/{id}/).
    """
    if isinstance(match_url_or_id, int):
        path = f"/matches/{match_url_or_id}/"
    else:
        path = match_url_or_id if match_url_or_id.startswith("/") else "/" + match_url_or_id
    url = HLTV_BASE + path
    logger.debug("Fetching match page: %s", url)
    r = _get(session, url)
    if r is None:
        return None
    html = r.text
    # Primary: data-demo-link="/download/demo/105453"
    for m in DATA_DEMO_LINK_RE.finditer(html):
        return int(m.group(1))
    for m in DEMOID_PATH_RE.finditer(html):
        return int(m.group(1))
    for m in DEMOID_PARAM_RE.finditer(html):
        return int(m.group(1))
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all(attrs={"data-demo-link": True}):
        val = tag.get("data-demo-link") or ""
        dm = re.search(r"/download/demo/(\d+)", val)
        if dm:
            return int(dm.group(1))
    for a in soup.find_all("a", href=True):
        m = DEMOID_PATH_RE.search(a["href"])
        if m:
            return int(m.group(1))
    return None


def discover_demo_ids_from_results(
    max_demos: Optional[int] = None,
) -> list[dict]:
    """
    Discover from results (offset=0, 100, ...). Results page always returns 100 matches;
    we only fetch match pages until we have max_demos (or all on page if ALL).
    Returns list of {"match_id": int, "match_url": str, "demo_id": int}.
    """
    session = _session()
    discovered: list[dict] = []
    offset = 0
    while True:
        match_links = get_match_links_from_results_page(session, offset)
        if not match_links:
            logger.info("No match links at offset=%s; stopping.", offset)
            break
        time.sleep(HLTV_DELAY_SECONDS)
        for match_id, match_url in match_links:
            if max_demos is not None and len(discovered) >= max_demos:
                logger.info("Reached max_demos=%s; stopping.", max_demos)
                break
            did = get_demo_id_from_match_page(session, match_url)
            if did is not None:
                discovered.append({
                    "match_id": match_id,
                    "match_url": match_url,
                    "demo_id": did,
                })
                logger.info("Match %s (%s) -> demo_id=%s (total: %s)", match_id, match_url, did, len(discovered))
            time.sleep(HLTV_DELAY_SECONDS)
        if max_demos is not None and len(discovered) >= max_demos:
            break
        offset += RESULTS_OFFSET_STEP
    return discovered




def get_match_ids_from_results(session: Any, event_id: int, max_matches: int = 500) -> list[int]:
    """Scrape results page for an event to get match IDs."""
    match_ids: list[int] = []
    offset = 0
    while len(match_ids) < max_matches:
        url = RESULTS_BASE.format(event_id=event_id, offset=offset)
        logger.info("Fetching results page: event_id=%s offset=%s", event_id, offset)
        r = _get(session, url)
        if r is None:
            break
        soup = BeautifulSoup(r.text, "html.parser")
        found_any = False
        for a in soup.find_all("a", href=True):
            m = MATCH_LINK_RE.search(a["href"])
            if m:
                mid = int(m.group(1))
                if mid not in match_ids:
                    match_ids.append(mid)
                    found_any = True
        if not found_any:
            break
        logger.info("Found %s match ID(s) on page (total: %s)", found_any and len(match_ids), len(match_ids))
        if len(match_ids) >= max_matches:
            break
        offset += 50  # HLTV often uses 50 per results page
        time.sleep(HLTV_DELAY_SECONDS)
    return match_ids[:max_matches]


def discover_demo_ids(
    event_id: int,
    *,
    use_event_page: bool = True,
    use_results_fallback: bool = True,
    max_from_results: int = 100,
) -> list[int]:
    """
    Discover all demo IDs for an event.
    Tries the classic event demos page first; if none found, can fall back to results + match pages.
    """
    session = _session()
    demo_ids: list[int] = []
    if use_event_page:
        demo_ids = get_demo_ids_from_event_page(session, event_id)
        logger.info("Event page discovery: %s demo IDs", len(demo_ids))
    if (not demo_ids) and use_results_fallback:
        logger.info("Falling back to results + match pages (max %s matches)", max_from_results)
        match_ids = get_match_ids_from_results(session, event_id, max_matches=max_from_results)
        for i, match_id in enumerate(match_ids):
            did = get_demo_id_from_match_page(session, match_id)
            if did is not None and did not in demo_ids:
                demo_ids.append(did)
                logger.info("Match %s -> demo_id=%s (total demos: %s)", match_id, did, len(demo_ids))
            time.sleep(HLTV_DELAY_SECONDS)
        logger.info("Results fallback: %s demo IDs", len(demo_ids))
    return demo_ids
