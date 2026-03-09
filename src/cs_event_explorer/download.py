"""Download demo .rar from HLTV (follow redirects, save to disk)."""
import logging
import time
from pathlib import Path
from typing import Any, Optional

from .config import HLTV_DELAY_SECONDS, DOWNLOAD_DIR
from .http_client import session as _session

logger = logging.getLogger(__name__)

# Primary: http://hltv.org/download/demo/{id} (user-specified)
DOWNLOAD_DEMO_URL = "http://hltv.org/download/demo/{demo_id}"
DOWNLOAD_PHP_URL = "http://hltv.org/interfaces/download.php?demoid={demo_id}"


def _download_session():
    return _session(accept="application/octet-stream,*/*;q=0.9")


def download_demo(
    demo_id: int,
    output_dir: Optional[Path] = None,
    *,
    session: Optional[Any] = None,
) -> Optional[Path]:
    """
    Download demo archive for demo_id from HLTV. Tries /download/demo/{id} then download.php?demoid=.
    Returns path to the saved .rar (or .zip) file, or None on failure.
    """
    output_dir = output_dir or DOWNLOAD_DIR
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    session = session or _download_session()

    urls_to_try = [
        DOWNLOAD_DEMO_URL.format(demo_id=demo_id),
        DOWNLOAD_PHP_URL.format(demo_id=demo_id),
    ]
    for url in urls_to_try:
        logger.info("Downloading demo_id=%s from %s", demo_id, url)
        try:
            r = session.get(url, allow_redirects=True, timeout=60, stream=True)
            final_url = r.url
            logger.info("Response status=%s, final URL: %s", r.status_code, final_url)
            if r.status_code != 200:
                logger.warning("Non-200 status for demo_id=%s: %s", demo_id, r.status_code)
                continue
            # Filename: from Content-Disposition or from URL path
            filename = None
            if "Content-Disposition" in r.headers:
                cd = r.headers["Content-Disposition"]
                if "filename=" in cd:
                    filename = cd.split("filename=", 1)[-1].strip('"\' \n\r').strip()
            if not filename:
                filename = final_url.rsplit("/", 1)[-1].split("?")[0]
            if not filename or "." not in filename:
                filename = f"demo_{demo_id}.rar"
            out_path = output_dir / filename
            size = 0
            with open(out_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
                        size += len(chunk)
            logger.info("Saved demo_id=%s to %s (%s bytes)", demo_id, out_path, size)
            return out_path
        except Exception as e:
            logger.warning("Download failed for demo_id=%s from %s: %s", demo_id, url, e)
            continue
    logger.error("All download URLs failed for demo_id=%s", demo_id)
    return None
