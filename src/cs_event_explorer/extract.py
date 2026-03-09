"""
Phase 3: Extract demo archives (.rar/.zip) and detect game version from .dem header.
CS2 = PBDEMS2, CSGO = HL2DEMO (first 8 bytes).
"""
import logging
import shutil
import tempfile
from pathlib import Path
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

# Demo file header stamps (first 8 bytes; CSGO may be 7-byte stamp)
CS2_HEADER = b"PBDEMS2\x00"
CSGO_HEADER = b"HL2DEMO\x00"
CSGO_HEADER_ALT = b"HL2DEMO"  # some demos use 7 bytes


def extract_archive(archive_path: Path, out_dir: Optional[Path] = None) -> Optional[Path]:
    """
    Extract .rar or .zip to out_dir (or a temp dir). Return path to the first .dem file found.
    Returns None if extraction fails or no .dem is found.
    """
    archive_path = Path(archive_path)
    if not archive_path.exists():
        logger.warning("Archive does not exist: %s", archive_path)
        return None
    if out_dir is None:
        out_dir = Path(tempfile.mkdtemp(prefix="cs_event_explorer_"))
        logger.debug("Extracting to temp dir: %s", out_dir)
    else:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
    try:
        import patoolib
        patoolib.extract_archive(str(archive_path), outdir=str(out_dir))
    except Exception as e:
        logger.warning("Extraction failed for %s: %s", archive_path, e)
        return None
    # Find first .dem file (case-insensitive)
    for p in out_dir.rglob("*.dem"):
        if p.is_file():
            logger.info("Extracted .dem: %s", p)
            return p
    logger.warning("No .dem file found in %s", out_dir)
    return None


def detect_game_version(dem_path: Path) -> str:
    """
    Read first 8 bytes of the demo file. Return 'cs2', 'csgo', or 'unknown'.
    """
    dem_path = Path(dem_path)
    if not dem_path.is_file():
        logger.warning("Demo file not found: %s", dem_path)
        return "unknown"
    try:
        with open(dem_path, "rb") as f:
            header = f.read(8)
    except OSError as e:
        logger.warning("Could not read demo header: %s", e)
        return "unknown"
    if len(header) < 8:
        return "unknown"
    if header == CS2_HEADER:
        return "cs2"
    if header == CSGO_HEADER or header.startswith(CSGO_HEADER_ALT):
        return "csgo"
    logger.debug("Unknown demo header: %r", header)
    return "unknown"


def extract_and_detect(archive_path: Path, out_dir: Optional[Path] = None) -> Optional[Tuple[Path, str]]:
    """
    Extract archive, find .dem, detect game version. Returns (dem_path, game_version) or None.
    Caller is responsible for cleaning up the extraction dir if a temp dir was used.
    """
    dem_path = extract_archive(archive_path, out_dir=out_dir)
    if dem_path is None:
        return None
    game_version = detect_game_version(dem_path)
    logger.info("Detected game version: %s (%s)", game_version, dem_path)
    return (dem_path, game_version)


def cleanup_extract_dir(dem_path: Path) -> None:
    """
    If dem_path is inside a temp dir (e.g. cs_event_explorer_*), remove that directory.
    Safe to call; only removes dirs that look like our temp prefix.
    """
    try:
        parent = dem_path.resolve().parent
        if "cs_event_explorer_" in parent.name and parent.exists():
            shutil.rmtree(parent, ignore_errors=True)
            logger.debug("Removed temp extract dir: %s", parent)
    except Exception as e:
        logger.debug("Cleanup skip: %s", e)
