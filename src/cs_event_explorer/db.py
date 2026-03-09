"""Database helpers: PostgreSQL (processed_demos, matches for discovery), ClickHouse (later)."""
import logging
from typing import Any, Dict, List, Optional

from .config import POSTGRES_URL

logger = logging.getLogger(__name__)


def get_processed_demo_ids() -> Optional[list[int]]:
    """
    Return set of HLTV demo_id that are already in processed_demos (any status).
    Returns None if PostgreSQL is not configured (caller should treat as empty).
    """
    if not POSTGRES_URL:
        logger.info("POSTGRES_URL not set — skipping processed_demos check (treating as no demos processed)")
        return None
    try:
        import psycopg
        with psycopg.connect(POSTGRES_URL) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT demo_id FROM processed_demos")
                rows = cur.fetchall()
                ids = [r[0] for r in rows]
                logger.info("Loaded %s already-processed demo ID(s) from PostgreSQL", len(ids))
                return ids
    except Exception as e:
        logger.warning("Could not load processed_demos (is Postgres running and migrated?): %s", e)
        return None


def filter_unprocessed_demo_ids(demo_ids: list[int], processed: Optional[list[int]]) -> list[int]:
    """Return demo_ids that are not in processed. If processed is None, return all."""
    if processed is None:
        return list(demo_ids)
    s = set(processed)
    return [did for did in demo_ids if did not in s]


def insert_discovered_demos(rows: List[Dict[str, Any]]) -> None:
    """
    Insert demo discovery into matches (hltv_match_id, hltv_demo_id, hltv_match_url).
    rows: list of {"match_id", "match_url", "demo_id"}. Other match columns stay null until parsed.
    """
    if not POSTGRES_URL or not rows:
        return
    try:
        import psycopg
        with psycopg.connect(POSTGRES_URL) as conn:
            with conn.cursor() as cur:
                for r in rows:
                    cur.execute(
                        """
                        INSERT INTO matches (hltv_match_id, hltv_demo_id, hltv_match_url, game_version)
                        VALUES (%s, %s, %s, 'unknown')
                        ON CONFLICT (hltv_match_id, hltv_demo_id) DO UPDATE SET
                            hltv_match_url = EXCLUDED.hltv_match_url
                        """,
                        (r["match_id"], r["demo_id"], r["match_url"]),
                    )
        logger.info("Inserted %s row(s) into matches (discovery)", len(rows))
    except Exception as e:
        logger.warning("Could not insert into matches: %s", e)


def ensure_match_row(hltv_demo_id: int, hltv_match_id: Optional[int] = None) -> None:
    """Ensure a match row exists for this demo (for event-id flow). Uses hltv_match_id or hltv_demo_id."""
    if not POSTGRES_URL:
        return
    mid = hltv_match_id or hltv_demo_id
    try:
        import psycopg
        with psycopg.connect(POSTGRES_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO matches (hltv_match_id, hltv_demo_id, game_version)
                    VALUES (%s, %s, 'unknown')
                    ON CONFLICT (hltv_match_id, hltv_demo_id) DO NOTHING
                    """,
                    (mid, hltv_demo_id),
                )
    except Exception as e:
        logger.debug("ensure_match_row: %s", e)


def update_match_game_version(demo_id: int, game_version: str) -> None:
    """Set game_version for the match with this hltv_demo_id (after extract+detect)."""
    if not POSTGRES_URL or game_version not in ("cs2", "csgo"):
        return
    try:
        import psycopg
        with psycopg.connect(POSTGRES_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE matches SET game_version = %s WHERE hltv_demo_id = %s",
                    (game_version, demo_id),
                )
                if cur.rowcount:
                    logger.info("Updated match game_version to %s for demo_id=%s", game_version, demo_id)
    except Exception as e:
        logger.warning("Could not update match game_version: %s", e)
