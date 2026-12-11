"""A small shared HTTP session with retries and a generic user agent."""

from __future__ import annotations

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


def make_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=4,
        backoff_factor=1.0,
        status_forcelist=(500, 502, 503, 504),
        allowed_methods=("GET",),
        # A 429 from Open-Meteo carries Retry-After of many hours. Honouring it
        # would hang the run; fail fast instead and let the caller decide.
        respect_retry_after_header=False,
    )
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.headers["User-Agent"] = "de-electricity-pipeline (portfolio data project)"
    return session
