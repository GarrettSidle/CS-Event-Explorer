"""
Phase 4/5: Write parsed demo data to PostgreSQL and ClickHouse.
"""
import logging
from typing import Any, Dict, List, Optional, Tuple

from .config import CLICKHOUSE_DATABASE, CLICKHOUSE_HOST, CLICKHOUSE_PORT, POSTGRES_URL

logger = logging.getLogger(__name__)


def write_parsed_to_db(
    parsed: Dict[str, Any],
    hltv_demo_id: int,
    game_version: str = "cs2",
    hltv_match_id: Optional[int] = None,
) -> Optional[Tuple[int, Dict[int, int]]]:
    """
    Upsert parsed data into PostgreSQL. Returns (match_id, player_id_by_steam) or None.
    - teams (by hltv_id), players (by steam_id), match (update), match_players, rounds, processed_demos.
    """
    if not POSTGRES_URL:
        logger.info("POSTGRES_URL not set; skipping DB write")
        return None

    try:
        import psycopg
    except ImportError:
        logger.warning("psycopg not installed; skipping DB write")
        return None

    teams = parsed.get("teams", [])
    players = parsed.get("players", [])
    match_data = parsed.get("match", {})
    rounds = parsed.get("rounds", [])

    if not teams:
        teams = [{"name": "CT", "hltv_id": 0}, {"name": "T", "hltv_id": 1}]

    try:
        with psycopg.connect(POSTGRES_URL) as conn:
            with conn.cursor() as cur:
                # Upsert teams
                team_id_by_name: Dict[str, int] = {}
                for t in teams:
                    cur.execute(
                        """
                        INSERT INTO teams (hltv_id, name) VALUES (%s, %s)
                        ON CONFLICT (hltv_id) DO UPDATE SET name = EXCLUDED.name
                        RETURNING id
                        """,
                        (t["hltv_id"], t["name"]),
                    )
                    row = cur.fetchone()
                    if row:
                        team_id_by_name[t["name"]] = row[0]

                # Upsert players
                player_id_by_steam: Dict[int, int] = {}
                for p in players:
                    steam_id = p.get("steam_id")
                    if not steam_id:
                        continue
                    name = (p.get("name") or "").strip()
                    cur.execute(
                        """
                        INSERT INTO players (steam_id, name) VALUES (%s, %s)
                        ON CONFLICT (steam_id) DO UPDATE SET name = COALESCE(EXCLUDED.name, players.name)
                        RETURNING id
                        """,
                        (steam_id, name or None),
                    )
                    row = cur.fetchone()
                    if row:
                        player_id_by_steam[steam_id] = row[0]

                # Get match row (from discovery)
                cur.execute(
                    "SELECT id, hltv_match_id, team_a_id, team_b_id FROM matches WHERE hltv_demo_id = %s",
                    (hltv_demo_id,),
                )
                match_row = cur.fetchone()
                if not match_row:
                    logger.warning("No match row for hltv_demo_id=%s; run discover first", hltv_demo_id)
                    return None
                match_id = match_row[0]
                team_a_id = team_id_by_name.get("CT") or list(team_id_by_name.values())[0] if team_id_by_name else None
                team_b_id = team_id_by_name.get("T") or (list(team_id_by_name.values())[1] if len(team_id_by_name) > 1 else team_a_id)

                # Update match with parsed data
                cur.execute(
                    """
                    UPDATE matches SET
                        map_name = %s, server_name = %s, team_a_id = %s, team_b_id = %s,
                        score_a = %s, score_b = %s, total_rounds = %s, overtime = %s,
                        duration_ticks = %s, duration_seconds = %s, game_version = %s
                    WHERE id = %s
                    """,
                    (
                        match_data.get("map_name") or "unknown",
                        match_data.get("server_name") or None,
                        team_a_id,
                        team_b_id,
                        match_data.get("score_a", 0),
                        match_data.get("score_b", 0),
                        match_data.get("total_rounds", 0),
                        match_data.get("overtime", False),
                        match_data.get("duration_ticks"),
                        match_data.get("duration_seconds"),
                        game_version,
                        match_id,
                    ),
                )

                # Insert match_players
                for p in players:
                    steam_id = p.get("steam_id")
                    pid = player_id_by_steam.get(steam_id) if steam_id else None
                    if not pid:
                        continue
                    team_name = (p.get("team_name") or "CT").strip()
                    tid = team_id_by_name.get(team_name)
                    if not tid:
                        tid = team_a_id if p.get("side") == "CT" else team_b_id
                    if not tid:
                        continue
                    cur.execute(
                        """
                        INSERT INTO match_players (match_id, player_id, team_id, side)
                        VALUES (%s, %s, %s, %s)
                        ON CONFLICT (match_id, player_id) DO UPDATE SET team_id = EXCLUDED.team_id, side = EXCLUDED.side
                        """,
                        (match_id, pid, tid, p.get("side", "CT")),
                    )

                # Insert rounds
                for r in rounds:
                    cur.execute(
                        """
                        INSERT INTO rounds (match_id, round_num, winner_side, end_reason, start_tick, end_tick,
                            duration_ticks, bomb_planted, bomb_site, ct_eq_val, t_eq_val)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (match_id, round_num) DO UPDATE SET
                            winner_side = EXCLUDED.winner_side, end_reason = EXCLUDED.end_reason,
                            start_tick = EXCLUDED.start_tick, end_tick = EXCLUDED.end_tick,
                            bomb_planted = EXCLUDED.bomb_planted, bomb_site = EXCLUDED.bomb_site
                        """,
                        (
                            match_id,
                            r["round_num"],
                            r.get("winner_side"),
                            r.get("end_reason"),
                            r.get("start_tick"),
                            r.get("end_tick"),
                            r.get("duration_ticks"),
                            r.get("bomb_planted", False),
                            r.get("bomb_site"),
                            r.get("ct_eq_val"),
                            r.get("t_eq_val"),
                        ),
                    )

                # Insert processed_demos
                cur.execute(
                    """
                    INSERT INTO processed_demos (demo_id, match_id, status, game_version)
                    VALUES (%s, %s, 'ok', %s)
                    ON CONFLICT (demo_id) DO UPDATE SET status = 'ok', match_id = EXCLUDED.match_id
                    """,
                    (hltv_demo_id, match_id, game_version),
                )

        logger.info("Wrote parsed data to PostgreSQL (match_id=%s)", match_id)
        return (match_id, player_id_by_steam)
    except Exception as e:
        logger.warning("DB write failed: %s", e)
        return None


def write_parsed_to_clickhouse(
    parsed: Dict[str, Any],
    match_id: int,
    player_id_by_steam: Dict[int, int],
) -> bool:
    """Bulk insert events into ClickHouse. player_id_by_steam maps steam_id -> PostgreSQL player id."""
    try:
        import clickhouse_connect
    except ImportError:
        logger.info("clickhouse_connect not installed; skipping ClickHouse write")
        return False

    client = None
    try:
        client = clickhouse_connect.get_client(
            host=CLICKHOUSE_HOST,
            port=CLICKHOUSE_PORT,
            database=CLICKHOUSE_DATABASE,
        )
    except Exception as e:
        logger.warning("ClickHouse connect failed: %s", e)
        return False

    mid = match_id
    mid_u64 = mid if mid >= 0 else (mid + 2**64)

    def _pid(sid) -> int:
        if sid is None:
            return 0
        try:
            s = int(sid) if isinstance(sid, (int, float)) else int(str(sid).split(".")[0])
            return player_id_by_steam.get(s, 0)
        except (ValueError, TypeError):
            return 0

    try:
        # Kill events
        kills = parsed.get("kill_events", [])
        if kills:
            rows = [
                (
                    mid_u64,
                    k["round_num"],
                    k["tick"],
                    _pid(k.get("attacker_steamid")),
                    _pid(k.get("victim_steamid")),
                    _pid(k.get("assister_steamid")),
                    str(k.get("weapon", "")),
                    k.get("headshot", 0),
                    k.get("wallbang", 0),
                    k.get("through_smoke", 0),
                    k.get("blind_kill", 0),
                    k.get("no_scope", 0),
                    k.get("trade_kill", 0),
                )
                for k in kills
            ]
            client.insert("kill_events", rows, column_names=[
                "match_id", "round_num", "tick", "attacker_id", "victim_id", "assister_id",
                "weapon", "headshot", "wallbang", "through_smoke", "blind_kill", "no_scope", "trade_kill",
            ])

        # Bomb events
        bombs = parsed.get("bomb_events", [])
        if bombs:
            rows = [
                (
                    mid_u64,
                    b["round_num"],
                    b["event_type"],
                    b["tick"],
                    b.get("site"),
                    _pid(b.get("player_steamid")),
                )
                for b in bombs
            ]
            client.insert("bomb_events", rows, column_names=[
                "match_id", "round_num", "event_type", "tick", "site", "player_id",
            ])

        # Utility events
        utils = parsed.get("utility_events", [])
        if utils:
            rows = [
                (
                    mid_u64,
                    u["round_num"],
                    u["tick"],
                    u["event_type"],
                    u.get("damage", 0),
                    u.get("enemies_flashed", 0),
                    _pid(u.get("attacker_steamid")),
                    _pid(u.get("victim_steamid")),
                )
                for u in utils
            ]
            client.insert("utility_events", rows, column_names=[
                "match_id", "round_num", "tick", "event_type", "damage", "enemies_flashed",
                "attacker_id", "victim_id",
            ])

        # Player-round stats
        prs = parsed.get("player_round_stats", [])
        if prs:
            rows = [
                (
                    mid_u64,
                    p["round_num"],
                    _pid(p.get("steam_id")),
                    p.get("kills", 0),
                    p.get("deaths", 0),
                    p.get("assists", 0),
                    p.get("damage", 0),
                    p.get("utility_damage", 0),
                    p.get("enemies_flashed", 0),
                    p.get("first_kill", 0),
                    p.get("first_death", 0),
                )
                for p in prs
            ]
            client.insert("player_round_stats", rows, column_names=[
                "match_id", "round_num", "player_id", "kills", "deaths", "assists",
                "damage", "utility_damage", "enemies_flashed", "first_kill", "first_death",
            ])

        logger.info("Wrote events to ClickHouse (match_id=%s)", match_id)
        return True
    except Exception as e:
        logger.warning("ClickHouse write failed: %s", e)
        return False
