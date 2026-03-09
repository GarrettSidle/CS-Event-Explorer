"""
Phase 4: Parse CS2 demos with awpy 2.x and map to our schemas.
Returns structured data for PostgreSQL (teams, players, matches, rounds) and ClickHouse (events).
"""
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


def _synthetic_team_id(name: str) -> int:
    """Deterministic int for teams without HLTV id (demo-sourced)."""
    return abs(hash(name)) % 2147483647


def parse_demo_cs2(dem_path: Path) -> Optional[Dict[str, Any]]:
    """
    Parse a CS2 demo with awpy 2.x. Returns a dict with keys:
    - header: map_name, server_name
    - teams: [{"name", "hltv_id"}]
    - players: [{"steam_id", "name", "team_name", "side"}]
    - match: map_name, server_name, score_a, score_b, total_rounds, overtime, duration_ticks, duration_seconds
    - rounds: [{"round_num", "winner_side", "end_reason", "start_tick", "end_tick", "bomb_planted", "bomb_site", "ct_eq_val", "t_eq_val"}]
    - kill_events, bomb_events, utility_events, player_round_stats, clutch_events, round_state_snapshots
    Returns None on parse failure.
    """
    dem_path = Path(dem_path)
    if not dem_path.is_file():
        logger.warning("Demo file not found: %s", dem_path)
        return None
    try:
        from awpy import Demo
    except ImportError:
        logger.error("awpy not installed; pip install awpy>=2.0")
        return None

    try:
        dem = Demo(str(dem_path), verbose=False)
        dem.parse()
    except Exception as e:
        logger.warning("Parse failed for %s: %s", dem_path, e)
        return None

    header = dem.header or {}
    map_name = header.get("map_name", "unknown")
    server_name = header.get("server_name") or ""

    # Build player list from ticks/kills (steamid, name, team)
    steam_to_player: Dict[str, Dict] = {}
    if dem.ticks is not None and not dem.ticks.is_empty():
        pdf = dem.ticks.to_pandas()
        for _, row in pdf.iterrows():
            sid = str(row.get("steamid", ""))
            if sid and sid not in steam_to_player:
                steam_to_player[sid] = {
                    "steam_id": int(sid) if sid.isdigit() else 0,
                    "name": str(row.get("name", "")),
                    "team_name": str(row.get("team_name", row.get("teamid", ""))),
                }

    if dem.kills is not None and not dem.kills.is_empty():
        pdf = dem.kills.to_pandas()
        for col in ["attacker_steamid", "victim_steamid", "assister_steamid"]:
            if col in pdf.columns:
                for sid in pdf[col].dropna().unique():
                    sid = str(sid).split(".")[0]
                    if sid.isdigit() and sid not in steam_to_player:
                        steam_to_player[sid] = {"steam_id": int(sid), "name": "", "team_name": ""}

    # Infer team names from rounds (winner: CT/T) and player sides
    team_names: set = set()
    for p in steam_to_player.values():
        tn = (p.get("team_name") or "").strip()
        if tn:
            team_names.add(tn)
    if not team_names:
        team_names = {"CT", "T"}

    teams = [{"name": n, "hltv_id": _synthetic_team_id(n)} for n in sorted(team_names)]

    # Map team_name -> side (CT/T) from rounds
    ct_team = "CT"
    t_team = "T"
    if dem.rounds is not None and not dem.rounds.is_empty():
        rdf = dem.rounds.to_pandas()
        if "winner" in rdf.columns:
            winners = rdf["winner"].dropna().unique()
            if len(winners) >= 2:
                ct_team = str(winners[0])
                t_team = str(winners[1])

    players = []
    for sid, p in steam_to_player.items():
        team_name = (p.get("team_name") or "").strip() or "CT"
        side = "CT" if team_name == ct_team else "T"
        players.append({
            "steam_id": p["steam_id"],
            "name": p.get("name") or "",
            "team_name": team_name,
            "side": side,
        })

    # Rounds
    rounds_list: List[Dict] = []
    if dem.rounds is not None and not dem.rounds.is_empty():
        rdf = dem.rounds.to_pandas()
        for _, row in rdf.iterrows():
            rnd = {
                "round_num": int(row.get("round_num", 0)),
                "winner_side": str(row.get("winner", "")) or None,
                "end_reason": _norm_end_reason(str(row.get("reason", ""))),
                "start_tick": int(row.get("start", 0)) if row.get("start") is not None else None,
                "end_tick": int(row.get("end", 0)) if row.get("end") is not None else None,
                "duration_ticks": None,
                "bomb_planted": row.get("bomb_plant") is not None,
                "bomb_site": _norm_bomb_site(str(row.get("bomb_site", ""))) or None,
                "ct_eq_val": None,
                "t_eq_val": None,
            }
            if rnd["start_tick"] and rnd["end_tick"]:
                rnd["duration_ticks"] = rnd["end_tick"] - rnd["start_tick"]
            rounds_list.append(rnd)

    # Match summary
    score_a, score_b = 0, 0
    for r in rounds_list:
        if r["winner_side"] == "CT":
            score_a += 1
        elif r["winner_side"] == "T":
            score_b += 1
    total_rounds = len(rounds_list)
    overtime = total_rounds > 24
    duration_ticks = None
    if dem.ticks is not None and not dem.ticks.is_empty() and "tick" in dem.ticks.columns:
        try:
            duration_ticks = int(dem.ticks["tick"].max())
        except Exception:
            pass
    duration_seconds = (duration_ticks / 128.0) if duration_ticks else None  # assume 128 tick

    match = {
        "map_name": map_name,
        "server_name": server_name,
        "score_a": score_a,
        "score_b": score_b,
        "total_rounds": total_rounds,
        "overtime": overtime,
        "duration_ticks": duration_ticks,
        "duration_seconds": round(duration_seconds, 2) if duration_seconds else None,
    }

    # Steam ID -> ordinal for events (we'll map to player_id when writing)
    steam_to_ord: Dict[str, int] = {sid: i for i, sid in enumerate(steam_to_player, 1)}

    # Kill events
    kill_events: List[Dict] = []
    if dem.kills is not None and not dem.kills.is_empty():
        pdf = dem.kills.to_pandas()
        for _, row in pdf.iterrows():
            attacker = str(row.get("attacker_steamid", "")).split(".")[0]
            victim = str(row.get("victim_steamid", "")).split(".")[0]
            assister = str(row.get("assister_steamid", "")).split(".")[0] if row.get("assister_steamid") is not None else ""
            kill_events.append({
                "round_num": int(row.get("round_num", 0)),
                "tick": int(row.get("tick", 0)),
                "attacker_steamid": attacker,
                "victim_steamid": victim,
                "assister_steamid": assister or None,
                "weapon": str(row.get("weapon_itemid", row.get("weapon", ""))),
                "headshot": 1 if row.get("headshot") else 0,
                "wallbang": 1 if row.get("wallbang") else 0,
                "through_smoke": 1 if row.get("thru_smoke") else 0,
                "blind_kill": 1 if row.get("blind") else 0,
                "no_scope": 1 if row.get("noscope") else 0,
                "trade_kill": 1 if row.get("wipe") else 0,
            })

    # Round tick ranges for mapping bomb tick -> round_num
    tick_to_round: Dict[int, int] = {}
    for r in rounds_list:
        st, et = r.get("start_tick"), r.get("end_tick")
        if st is not None and et is not None:
            for t in range(st, et + 1):
                tick_to_round[t] = r["round_num"]

    # Bomb events
    bomb_events: List[Dict] = []
    if dem.bomb is not None and not dem.bomb.is_empty():
        pdf = dem.bomb.to_pandas()
        for _, row in pdf.iterrows():
            ev = str(row.get("event", "")).lower()
            if ev not in ("plant", "defuse", "explode"):
                continue
            tick = int(row.get("tick", 0))
            bomb_events.append({
                "round_num": tick_to_round.get(tick, 0),
                "event_type": ev,
                "tick": tick,
                "site": _norm_bomb_site(str(row.get("bombsite", ""))) or None,
                "player_steamid": str(row.get("steamid", "")).split(".")[0] if row.get("steamid") else None,
            })

    # Utility events (flash, HE, Molotov from damages/infernos/grenades)
    utility_events: List[Dict] = []
    if dem.damages is not None and not dem.damages.is_empty():
        pdf = dem.damages.to_pandas()
        for _, row in pdf.iterrows():
            weapon = str(row.get("weapon", "")).lower()
            if "hegrenade" in weapon or "he_" in weapon or weapon == "he":
                utility_events.append({
                    "round_num": int(row.get("round_num", 0)),
                    "tick": int(row.get("tick", 0)),
                    "event_type": "he",
                    "damage": int(row.get("dmg_health_real", row.get("dmg_health", 0))),
                    "enemies_flashed": 0,
                    "attacker_steamid": str(row.get("attacker_steamid", "")).split(".")[0],
                    "victim_steamid": str(row.get("victim_steamid", "")).split(".")[0],
                })

    if dem.grenades is not None and not dem.grenades.is_empty():
        pdf = dem.grenades.to_pandas()
        for _, row in pdf.iterrows():
            gt = str(row.get("grenade_type", "")).lower()
            if "flash" in gt:
                utility_events.append({
                    "round_num": int(row.get("round_num", 0)),
                    "tick": int(row.get("tick", 0)),
                    "event_type": "flash",
                    "damage": 0,
                    "enemies_flashed": 0,
                    "attacker_steamid": str(row.get("thrower_steamid", "")).split(".")[0],
                    "victim_steamid": None,
                })

    # Player-round stats (aggregate from kills/damages)
    player_round_stats: List[Dict] = []
    # Simplified: one row per (round, steamid) with kills, deaths, assists, damage
    prs: Dict[tuple, Dict] = {}
    for k in kill_events:
        rn = k["round_num"]
        for role, sid in [("attacker", k["attacker_steamid"]), ("victim", k["victim_steamid"]), ("assister", k.get("assister_steamid"))]:
            if not sid:
                continue
            key = (rn, sid)
            if key not in prs:
                prs[key] = {"round_num": rn, "steam_id": sid, "kills": 0, "deaths": 0, "assists": 0, "damage": 0, "first_kill": 0, "first_death": 0}
            if role == "attacker":
                prs[key]["kills"] += 1
            elif role == "victim":
                prs[key]["deaths"] += 1
            elif role == "assister":
                prs[key]["assists"] += 1
    player_round_stats = list(prs.values())

    # Clutch events (simplified stub)
    clutch_events: List[Dict] = []

    # Round state snapshots (simplified: use round start/end ticks)
    round_state_snapshots: List[Dict] = []

    return {
        "header": {"map_name": map_name, "server_name": server_name},
        "teams": teams,
        "players": players,
        "match": match,
        "rounds": rounds_list,
        "kill_events": kill_events,
        "bomb_events": bomb_events,
        "utility_events": utility_events,
        "player_round_stats": player_round_stats,
        "clutch_events": clutch_events,
        "round_state_snapshots": round_state_snapshots,
        "steam_to_ord": steam_to_ord,
    }


def _norm_end_reason(r: str) -> Optional[str]:
    r = (r or "").lower()
    if "kill" in r or "elimination" in r:
        return "elimination"
    if "explode" in r or "bomb" in r:
        return "bomb_explode"
    if "defuse" in r:
        return "defuse"
    if "time" in r:
        return "time"
    return r or None


def _norm_bomb_site(s: str) -> Optional[str]:
    s = (s or "").strip().upper()
    if "a" in s or s == "A":
        return "A"
    if "b" in s or s == "B":
        return "B"
    return None
