"""SEC EDGAR access.

Implements the access etiquette the SEC requires of automated tools:

* a descriptive ``User-Agent`` including a contact address;
* a contact address is required: without one nothing is requested (a
  document already in the cache is still served);
* conservative throttling (default 5 requests/second, never more than the
  SEC's ceiling of 10 whatever the setting), with exponential backoff on
  403/429/5xx responses;
* a local on-disk cache so filings are fetched at most once per machine —
  re-running an analysis touches EDGAR only for documents not yet cached.

URL handling covers the shapes found in deal spreadsheets: direct document
links (``…/ddefm14a.htm``), accession folder links, ``…-index.htm`` pages
and legacy full-submission ``.txt`` files (from which the primary document
is extracted).
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Optional

from .config import Config


class EdgarError(Exception):
    pass


#: The SEC's fair-access ceiling for automated tools, in requests per second.
#: A higher setting is brought down to it.
SEC_MAX_REQUESTS_PER_SECOND = 10.0


@dataclass
class Filing:
    url: str            # URL actually fetched (post-resolution)
    requested_url: str  # URL as given in the input
    content: str
    from_cache: bool
    content_type: str = ""


_PRIMARY_DOC_HINTS = (
    "defm14a", "sc14d9", "14d9", "def14a", "prem14a", "defs14a",
    "s-4", "s4", "proxy", "merger",
)
_SKIP_DOC_HINTS = ("ex-", "ex99", "exh", "graphic", ".jpg", ".gif", ".png",
                   "xslF345", ".xml", ".xsd", ".css", ".js", ".paper", "-index")


class EdgarClient:
    def __init__(self, config: Optional[Config] = None):
        self.config = config or Config()
        self._lock = threading.Lock()
        self._last_request = 0.0
        os.makedirs(self.config.cache_dir, exist_ok=True)

    # --- low level --------------------------------------------------------

    def _throttle(self) -> None:
        rate = min(max(0.5, self.config.requests_per_second),
                   SEC_MAX_REQUESTS_PER_SECOND)
        min_interval = 1.0 / rate
        with self._lock:
            wait = self._last_request + min_interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last_request = time.monotonic()

    def _cache_path(self, url: str) -> str:
        key = hashlib.sha1(url.encode("utf-8")).hexdigest()
        return os.path.join(self.config.cache_dir, key + ".cache")

    def _get(self, url: str) -> tuple[str, str]:
        """Fetch a URL (with cache); returns (content, content_type)."""
        cpath = self._cache_path(url)
        if os.path.exists(cpath):
            with open(cpath, encoding="utf-8", errors="replace") as fh:
                header = fh.readline().rstrip("\n")
                return fh.read(), header
        if not self.config.contact.strip():
            raise EdgarError(
                "A contact e-mail is required before anything is requested "
                "from EDGAR (Config.contact, --email, or Settings in the "
                "app): the SEC asks automated tools to say who is asking.")
        delay = 1.0
        last_err: Optional[Exception] = None
        for attempt in range(self.config.max_retries + 1):
            self._throttle()
            req = urllib.request.Request(url, headers={
                "User-Agent": self.config.user_agent(),
                "Accept-Encoding": "identity",
                "Host": "www.sec.gov",
            })
            try:
                with urllib.request.urlopen(req, timeout=self.config.timeout) as resp:
                    ctype = resp.headers.get("Content-Type", "")
                    raw = resp.read()
                content = raw.decode("utf-8", errors="replace")
                with open(cpath, "w", encoding="utf-8") as fh:
                    fh.write(ctype + "\n")
                    fh.write(content)
                return content, ctype
            except urllib.error.HTTPError as err:
                last_err = err
                if err.code in (403, 429) or err.code >= 500:
                    time.sleep(delay)
                    delay *= 2
                    continue
                raise EdgarError(f"HTTP {err.code} fetching {url}") from err
            except (urllib.error.URLError, http.client.HTTPException,
                    TimeoutError, OSError) as err:
                # Includes IncompleteRead: truncated transfers are retried
                # like any other transient network failure.
                last_err = err
                time.sleep(delay)
                delay *= 2
        raise EdgarError(f"Failed to fetch {url}: {last_err}")

    # --- URL resolution -----------------------------------------------------

    @staticmethod
    def _normalise_url(url: str) -> str:
        url = (url or "").strip()
        if not url:
            raise EdgarError("Empty filing URL")
        if url.startswith("www."):
            url = "https://" + url
        if url.startswith("http://"):
            url = "https://" + url[len("http://"):]
        if not url.startswith("https://"):
            if url.startswith("/Archives"):
                url = "https://www.sec.gov" + url
            else:
                raise EdgarError(f"Unsupported URL: {url}")
        return url

    def _pick_from_index(self, folder_url: str) -> str:
        """Choose the primary document from an accession folder listing."""
        base = folder_url.rstrip("/")
        listing, _ = self._get(base + "/index.json")
        try:
            items = json.loads(listing)["directory"]["item"]
        except (json.JSONDecodeError, KeyError) as err:
            raise EdgarError(f"Cannot parse index for {folder_url}") from err
        candidates = []
        for item in items:
            name = item.get("name", "")
            lname = name.lower()
            if not lname.endswith((".htm", ".html", ".txt")):
                continue
            if any(h in lname for h in _SKIP_DOC_HINTS):
                continue
            size = int(item.get("size") or 0)
            hint = any(h in lname for h in _PRIMARY_DOC_HINTS)
            candidates.append((hint, size, name))
        if not candidates:
            raise EdgarError(f"No document candidates in {folder_url}")
        candidates.sort(key=lambda c: (not c[0], -c[1]))
        return base + "/" + candidates[0][2]

    def resolve(self, url: str) -> str:
        """Resolve any supported EDGAR URL shape to a fetchable document URL."""
        url = self._normalise_url(url)
        lower = url.lower()
        if lower.endswith(("-index.htm", "-index.html")):
            m = re.match(r"(https://www\.sec\.gov/archives/edgar/data/\d+/)([\d-]+)-index",
                         lower)
            if m:
                accession = m.group(2).replace("-", "")
                return self._pick_from_index(
                    f"https://www.sec.gov/Archives/edgar/data/"
                    f"{m.group(1).rstrip('/').rsplit('/', 1)[-1]}/{accession}")
            return self._pick_from_index(url.rsplit("/", 1)[0])
        if lower.endswith("/") or re.search(r"/\d{10,}$", lower):
            return self._pick_from_index(url)
        # Truncated accession links ("…/0000950153-00-") occasionally appear
        # in deal exports: resolve via the parent folder.
        if lower.rsplit("/", 1)[-1].endswith("-"):
            return self._pick_from_index(url.rsplit("/", 1)[0])
        return url

    # --- public API -----------------------------------------------------------

    def fetch(self, url: str) -> Filing:
        requested = url
        resolved = self.resolve(url)
        cached = os.path.exists(self._cache_path(resolved))
        content, ctype = self._get(resolved)
        # Legacy full-submission files: extract the primary <DOCUMENT> body.
        if resolved.lower().endswith(".txt") and "<DOCUMENT>" in content[:20000]:
            content = self._extract_primary_document(content)
        return Filing(url=resolved, requested_url=requested, content=content,
                      from_cache=cached, content_type=ctype)

    @staticmethod
    def _extract_primary_document(submission: str) -> str:
        """Pull the proxy/14D-9 body out of a full-submission text file."""
        docs = re.split(r"<DOCUMENT>", submission)[1:]
        best = ""
        best_rank = (False, 0)
        for doc in docs:
            m = re.search(r"<TYPE>\s*([^\s<]+)", doc)
            dtype = (m.group(1) if m else "").upper()
            if any(t in dtype for t in ("GRAPHIC", "EX-", "ZIP", "EXCEL")):
                continue
            body = doc.split("<TEXT>", 1)[-1]
            hint = any(t in dtype for t in ("14A", "14D", "S-4"))
            rank = (hint, len(body))
            if rank > best_rank:
                best_rank = rank
                best = body
        return best or submission
