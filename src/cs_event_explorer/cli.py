"""CLI for CS Event Explorer (Phase 2: discover + download)."""
import argparse
import logging
import shutil
import sys
import time
from pathlib import Path

from .config import DOWNLOAD_DIR, HLTV_DELAY_SECONDS, POSTGRES_URL
from .db import ensure_match_row, filter_unprocessed_demo_ids, get_processed_demo_ids, insert_discovered_demos, update_match_game_version
from .discovery import discover_demo_ids, discover_demo_ids_from_results
from .download import download_demo
from .extract import extract_and_detect
from .parser import parse_demo_cs2
from .writer import write_parsed_to_clickhouse, write_parsed_to_db


# Sentinel: user passed --from-results ALL (download all demos from results)
FROM_RESULTS_ALL = object()


def _parse_from_results(value: str):
    """Parse --from-results: integer or 'ALL' (case-insensitive)."""
    if value.strip().upper() == "ALL":
        return FROM_RESULTS_ALL
    try:
        n = int(value)
        if n < 1:
            raise argparse.ArgumentTypeError("must be >= 1 or ALL")
        return n
    except ValueError:
        raise argparse.ArgumentTypeError("must be an integer or ALL")


def _setup_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stdout,
    )
    # Reduce noise from requests/urllib3
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def cmd_discover(args: argparse.Namespace) -> int:
    """Run Phase 2: discover demo IDs, optionally filter by processed_demos, then download (or dry-run)."""
    _setup_logging(getattr(args, "verbose", False))
    log = logging.getLogger(__name__)
    log.info("=== Phase 2: HLTV discovery and download ===")
    log.info("Dry run: %s", args.dry_run)
    log.info("Download dir: %s", args.download_dir)
    log.info("PostgreSQL configured: %s", bool(POSTGRES_URL))

    if args.from_results is None and args.event_id is None:
        log.error("Either --from-results N|ALL or --event-id ID is required.")
        return 1

    # 1) Discover
    if args.from_results is not None:
        # Source: https://www.hltv.org/results?offset=0,100,200,... ; count = N or ALL
        max_demos = None if args.from_results is FROM_RESULTS_ALL else args.from_results
        log.info("Source: results (offset 0, 100, 200, ...). How many: %s", "ALL" if max_demos is None else max_demos)
        log.info("--- Step 1: Discovering from results (full match URLs, data-demo-link) ---")
        discovered = discover_demo_ids_from_results(max_demos=max_demos)
        insert_discovered_demos(discovered)
        all_demo_ids = [d["demo_id"] for d in discovered]
    else:
        log.info("Event ID: %s", args.event_id)
        log.info("Limit: %s", args.limit if args.limit else "no limit")
        log.info("--- Step 1: Discovering demo IDs for event %s ---", args.event_id)
        event_demo_ids = discover_demo_ids(
            args.event_id,
            use_event_page=True,
            use_results_fallback=True,
            max_from_results=args.max_matches or 100,
        )
        all_demo_ids = event_demo_ids
    log.info("Discovery complete: %s total demo ID(s)", len(all_demo_ids))
    if not all_demo_ids:
        log.warning("No demo IDs found.")
        return 0

    # 2) Filter by processed
    processed = get_processed_demo_ids()
    to_download = filter_unprocessed_demo_ids(all_demo_ids, processed)
    skipped = len(all_demo_ids) - len(to_download)
    if skipped:
        log.info("Skipping %s already-processed demo(s). %s remaining to download.", skipped, len(to_download))
    else:
        log.info("No processed filter: %s demo(s) to download.", len(to_download))

    # Apply limit (only when using --event-id; --from-results already caps discovery)
    if args.limit and len(to_download) > args.limit:
        to_download = to_download[: args.limit]
        log.info("Applied limit: downloading first %s demo(s).", args.limit)

    if not to_download:
        log.info("Nothing to download. Exiting.")
        return 0

    if args.dry_run:
        log.info("--- Dry run: would download %s demo(s): %s ---", len(to_download), to_download[:20])
        if len(to_download) > 20:
            log.info("... and %s more", len(to_download) - 20)
        return 0

    # 3) Download + extract & detect (Phase 3)
    log.info("--- Step 2: Download and extract (Phase 2+3) ---")
    out_dir = Path(args.download_dir)
    if out_dir.exists():
        log.info("Wiping demos folder: %s", out_dir)
        shutil.rmtree(out_dir, ignore_errors=True)
    success = 0
    for i, demo_id in enumerate(to_download):
        log.info("Download %s/%s: demo_id=%s", i + 1, len(to_download), demo_id)
        path = download_demo(demo_id, output_dir=out_dir)
        if path:
            success += 1
            log.info("OK: %s", path)
            # Phase 3: extract .rar/.zip and detect game version (into subdir per archive)
            extract_dir = out_dir / f"extract_{path.stem}"
            result = extract_and_detect(path, out_dir=extract_dir)
            if result:
                dem_path, game_version = result
                log.info("Extracted .dem: %s | game_version: %s", dem_path, game_version)
                update_match_game_version(demo_id, game_version)
                # Phase 4: parse and write to DB
                if game_version == "cs2":
                    ensure_match_row(demo_id)
                    parsed = parse_demo_cs2(dem_path)
                    if parsed:
                        log.info("Parsed demo successfully")
                        res = write_parsed_to_db(parsed, hltv_demo_id=demo_id, game_version=game_version)
                        if res:
                            match_id, player_map = res
                            write_parsed_to_clickhouse(parsed, match_id, player_map)
                elif game_version == "csgo":
                    log.info("CSGO parsing (awpy 1.x subprocess) not yet implemented")
        else:
            log.warning("Failed: demo_id=%s", demo_id)
        if i < len(to_download) - 1:
            time.sleep(HLTV_DELAY_SECONDS)
    log.info("=== Done: %s/%s downloaded (extract+detect applied) ===", success, len(to_download))
    return 0 if success else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="CS Event Explorer — HLTV demo ingestion")
    sub = parser.add_subparsers(dest="command", required=True)
    # discover
    p = sub.add_parser("discover", help="Discover and download demos from HLTV results or by event (Phase 2)")
    p.add_argument(
        "--from-results",
        type=_parse_from_results,
        default=None,
        metavar="N|ALL",
        help="Use https://www.hltv.org/results?offset=0,100,200,... ; N = how many demos to download, ALL = all demos",
    )
    p.add_argument("--event-id", type=int, default=None, help="HLTV event ID (use with event-based discovery; ignored if --from-results set)")
    p.add_argument("--limit", type=int, default=None, help="Max demos to download when using --event-id (default: all)")
    p.add_argument("--max-matches", type=int, default=100, help="Max match pages when using event fallback")
    p.add_argument("--dry-run", action="store_true", help="Only discover and log; do not download")
    p.add_argument("--download-dir", type=Path, default=DOWNLOAD_DIR, help="Directory to save .rar files")
    p.add_argument("-v", "--verbose", action="store_true", help="Debug logging")
    p.set_defaults(func=cmd_discover)
    # extract (Phase 3: test extract + detect on a local .rar/.zip)
    q = sub.add_parser("extract", help="Extract archive and detect game version (Phase 3)")
    q.add_argument("archive", type=Path, help="Path to .rar or .zip")
    q.add_argument("-o", "--out-dir", type=Path, default=None, help="Extraction dir (default: temp)")
    q.add_argument("-v", "--verbose", action="store_true", help="Debug logging")
    q.set_defaults(func=cmd_extract)
    # parse (Phase 4: parse .dem and optionally write to DB)
    r = sub.add_parser("parse", help="Parse .dem file and optionally write to DB (Phase 4)")
    r.add_argument("dem", type=Path, help="Path to .dem file")
    r.add_argument("--demo-id", type=int, default=None, help="HLTV demo_id (for DB write; required if --write)")
    r.add_argument("--write", action="store_true", help="Write parsed data to PostgreSQL + ClickHouse")
    r.add_argument("-v", "--verbose", action="store_true", help="Debug logging")
    r.set_defaults(func=cmd_parse)
    args = parser.parse_args()
    return args.func(args)


def cmd_parse(args: argparse.Namespace) -> int:
    """Phase 4: parse .dem and optionally write to DB."""
    _setup_logging(getattr(args, "verbose", False))
    log = logging.getLogger(__name__)
    path = Path(args.dem)
    if not path.exists():
        log.error("Demo file not found: %s", path)
        return 1
    parsed = parse_demo_cs2(path)
    if not parsed:
        log.error("Parse failed.")
        return 1
    log.info("Parsed: map=%s rounds=%s kills=%s", parsed["match"]["map_name"], len(parsed["rounds"]), len(parsed["kill_events"]))
    if args.write:
        if args.demo_id is None:
            log.error("--demo-id required when using --write")
            return 1
        ensure_match_row(args.demo_id)
        res = write_parsed_to_db(parsed, hltv_demo_id=args.demo_id, game_version="cs2")
        if res:
            match_id, player_map = res
            write_parsed_to_clickhouse(parsed, match_id, player_map)
            log.info("Written to PostgreSQL and ClickHouse")
        else:
            log.warning("DB write failed (match row exists for demo_id?)")
    return 0


def cmd_extract(args: argparse.Namespace) -> int:
    """Phase 3: extract archive and detect game version."""
    _setup_logging(getattr(args, "verbose", False))
    log = logging.getLogger(__name__)
    path = Path(args.archive)
    if not path.exists():
        log.error("Archive not found: %s", path)
        return 1
    result = extract_and_detect(path, out_dir=args.out_dir)
    if result:
        dem_path, game_version = result
        log.info("dem_path: %s", dem_path)
        log.info("game_version: %s", game_version)
        return 0
    log.error("Extract or detect failed.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
