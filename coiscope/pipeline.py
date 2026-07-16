"""Batch pipeline: deal list in, scored deals out."""

from __future__ import annotations

import datetime as _dt
import os
import re
import threading
import traceback
from dataclasses import dataclass, field
from typing import Callable, List, Optional


# Target names that indicate a closed-end fund / trust / yield partnership
# rather than an operating company (word-boundary matched, conservative:
# REITs and realty trusts are deliberately NOT flagged).
_NON_OPERATING_TARGET = re.compile(
    r"\bFUNDS?\b|\bPORTFOLIOS?\b|\bMUNICIPAL\b|\bTAX[- ](?:EXEMPT|FREE)\b"
    r"|\bINCOME (?:PARTNERS|FUND|TRUST|PARTNERSHIP)\b"
    r"|\bCAPITAL APPRECIATION\b|\b(?:19|20)\d{2}-[A-Z]\b(?:\s+LTD)?",
    re.IGNORECASE)

from . import RULESET_VERSION, __version__
from .config import Config
from .edgar import EdgarClient, EdgarError, Filing
from .scoring import score_document, ScoreCard


#: URL scheme for documents shipped with the package (offline demo mode).
BUNDLED_SCHEME = "bundled://"


@dataclass
class DealInput:
    row: int                    # 1-based row in the source spreadsheet
    url: str
    target_name: str = ""
    acquirer_name: str = ""
    date_announced: str = ""
    advisor_code: str = ""      # e.g. "HOULIHAN-LOKEY"
    extra: dict = field(default_factory=dict)


@dataclass
class DealResult:
    deal: DealInput
    status: str                       # "ok" | "error" | "skipped"
    card: Optional[ScoreCard] = None
    resolved_url: str = ""
    error: str = ""
    fetched_from_cache: bool = False

    def to_dict(self) -> dict:
        return {
            "row": self.deal.row,
            "target": self.deal.target_name,
            "acquirer": self.deal.acquirer_name,
            "date_announced": self.deal.date_announced,
            "advisor_code": self.deal.advisor_code,
            "url": self.deal.url,
            "resolved_url": self.resolved_url,
            "status": self.status,
            "error": self.error,
            "from_cache": self.fetched_from_cache,
            "analysis": self.card.to_dict() if self.card else None,
        }


ProgressFn = Callable[[int, int, "DealResult"], None]


class Pipeline:
    """Deal-level orchestration.

    ``db`` (a :class:`coiscope.db.CoiDatabase`) is optional: when provided,
    every result is persisted as it is produced, so runs are resumable and
    the accumulated dataset survives across sessions.
    """

    def __init__(self, config: Optional[Config] = None, db=None):
        self.config = config or Config()
        self.client = EdgarClient(self.config)
        self.db = db

    def process_deal(self, deal: DealInput) -> DealResult:
        if not (deal.url or "").strip():
            return DealResult(deal=deal, status="skipped",
                              error="No SEC link in the input row")
        try:
            if deal.url.startswith(BUNDLED_SCHEME):
                filing = self._fetch_bundled(deal.url)
            else:
                filing = self.client.fetch(deal.url)
        except EdgarError as err:
            return DealResult(deal=deal, status="error", error=str(err))
        except Exception as err:  # noqa: BLE001 — keep the batch running
            return DealResult(deal=deal, status="error",
                              error=f"Unexpected fetch error: {err}")
        try:
            card = score_document(filing.content,
                                  advisor_code=deal.advisor_code,
                                  config=self.config,
                                  content_hint=filing.url)
        except Exception as err:  # noqa: BLE001
            return DealResult(deal=deal, status="error", resolved_url=filing.url,
                              error=f"Scoring error: {err}\n{traceback.format_exc(limit=3)}")
        if _NON_OPERATING_TARGET.search(deal.target_name or ""):
            # Closed-end funds, unit trusts and yield partnerships file the
            # same forms but are not operating-company M&A; flag them so
            # sample construction can exclude them deliberately.
            card.flags.append("FUND_OR_TRUST_TARGET")
        return DealResult(deal=deal, status="ok", card=card,
                          resolved_url=filing.url,
                          fetched_from_cache=filing.from_cache)

    @staticmethod
    def _fetch_bundled(url: str) -> Filing:
        name = os.path.basename(url[len(BUNDLED_SCHEME):])
        path = os.path.join(os.path.dirname(__file__), "benchmarks", name)
        if not os.path.exists(path):
            raise EdgarError(f"Bundled document not found: {name}")
        with open(path, encoding="utf-8") as fh:
            return Filing(url=url, requested_url=url, content=fh.read(),
                          from_cache=True)

    def _finish(self, result: DealResult) -> DealResult:
        if self.db is not None:
            try:
                self.db.record_result(result, ruleset=RULESET_VERSION)
            except Exception:  # noqa: BLE001 — persistence must not kill a run
                pass
        return result

    def run(self, deals: List[DealInput],
            progress: Optional[ProgressFn] = None,
            stop_flag: Optional[Callable[[], bool]] = None,
            workers: Optional[int] = None) -> List[DealResult]:
        """Process deals, in parallel when ``workers`` > 1.

        Network access stays polite regardless of the worker count: all
        threads share one rate-limited EDGAR client, so parallelism overlaps
        download latency and parsing without exceeding the request budget.
        Results are returned in input order.
        """
        import concurrent.futures as _fut

        n_workers = workers if workers is not None else self.config.parallel_workers
        n_workers = max(1, min(int(n_workers), 16))
        total = len(deals)
        results: List[DealResult] = []
        done_lock = threading.Lock()

        if n_workers == 1:
            for i, deal in enumerate(deals, start=1):
                if stop_flag and stop_flag():
                    break
                result = self._finish(self.process_deal(deal))
                results.append(result)
                if progress:
                    progress(i, total, result)
            return results

        counter = {"done": 0}
        with _fut.ThreadPoolExecutor(max_workers=n_workers) as pool:
            futures = {}
            for deal in deals:
                if stop_flag and stop_flag():
                    break
                futures[pool.submit(self._guarded_process, deal, stop_flag)] = deal
            for future in _fut.as_completed(futures):
                result = self._finish(future.result())
                with done_lock:
                    counter["done"] += 1
                    results.append(result)
                    if progress:
                        progress(counter["done"], total, result)
        results.sort(key=lambda r: r.deal.row)
        return results

    def _guarded_process(self, deal: DealInput,
                         stop_flag: Optional[Callable[[], bool]]) -> DealResult:
        if stop_flag and stop_flag():
            return DealResult(deal=deal, status="skipped",
                              error="Run stopped before this deal")
        return self.process_deal(deal)

    def run_manifest(self) -> dict:
        return {
            "tool": "COIScope",
            "version": __version__,
            "ruleset": RULESET_VERSION,
            "timestamp": _dt.datetime.now().isoformat(timespec="seconds"),
            "scoring_options": self.config.scoring_fingerprint(),
        }
