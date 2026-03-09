"""
HTTP client for HLTV. Uses curl_cffi when available to impersonate Chrome's TLS fingerprint
(bypasses Cloudflare 403). Falls back to requests otherwise.
"""
import logging
from typing import Any, Optional

from .config import HLTV_ACCEPT_HTML, hltv_headers

logger = logging.getLogger(__name__)

_curl_cffi: Optional[Any] = None
try:
    from curl_cffi import requests as curl_requests
    _curl_cffi = curl_requests
except ImportError:
    pass

import requests as std_requests


def session(accept: Optional[str] = None):
    """
    Return a session that looks like Chrome (headers + TLS fingerprint when using curl_cffi).
    Use this for all HLTV requests to avoid 403.
    """
    if accept is None:
        accept = HLTV_ACCEPT_HTML
    headers = hltv_headers(accept=accept)
    if _curl_cffi is not None:
        # Impersonate Chrome at TLS level (JA3) so Cloudflare accepts the request
        s = _curl_cffi.Session(impersonate="chrome")
        s.headers.update(headers)
        logger.info("Using curl_cffi (Chrome TLS impersonation) for HLTV requests")
        return s
    s = std_requests.Session()
    s.headers.update(headers)
    logger.info("Using requests (no TLS impersonation); install curl_cffi to avoid 403 on Cloudflare")
    return s
