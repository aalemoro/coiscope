"""Persistent deal/result store (SQLite, standard library).

One database file (default ``coiscope.db`` in the working directory) holds
every deal COIScope has ever seen — loaded from spreadsheets or discovered
autonomously on EDGAR — together with the latest analysis of each. This
makes runs incremental across sessions: already-scored deals are skipped,
newly discovered filings are merged in without duplicates, and exports can
cover the full accumulated dataset.

Deduplication key: the EDGAR accession number when it can be derived from
the URL, otherwise the normalised URL itself.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
from typing import Dict, Iterable, List, Optional

from .pipeline import DealInput, DealResult


DEFAULT_DB = "coiscope.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS deals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key TEXT UNIQUE NOT NULL,
    source TEXT NOT NULL,              -- 'spreadsheet' | 'discovery' | 'manual'
    source_detail TEXT DEFAULT '',     -- file name / discovery query
    row INTEGER,                       -- row in the source spreadsheet, if any
    url TEXT NOT NULL,
    accession TEXT DEFAULT '',
    form_type TEXT DEFAULT '',
    cik TEXT DEFAULT '',
    date_announced TEXT DEFAULT '',
    target_name TEXT DEFAULT '',
    acquirer_name TEXT DEFAULT '',
    advisor_code TEXT DEFAULT '',
    added_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS results (
    deal_id INTEGER PRIMARY KEY REFERENCES deals(id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    ruleset TEXT DEFAULT '',
    scored_at TEXT NOT NULL,
    fees INTEGER,
    ties INTEGER,
    coi REAL,
    confidence TEXT DEFAULT '',
    flags TEXT DEFAULT '',
    bank TEXT DEFAULT '',
    bank_resolution TEXT DEFAULT '',
    resolved_url TEXT DEFAULT '',
    error TEXT DEFAULT '',
    description TEXT DEFAULT '',
    analysis_json TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_deals_accession ON deals(accession);
CREATE INDEX IF NOT EXISTS idx_results_status ON results(status);
"""

_ACCESSION_RE = re.compile(r"(\d{10}-?\d{2}-?\d{6})")


def accession_from_url(url: str) -> str:
    """Derive the EDGAR accession number from any supported URL shape."""
    m = _ACCESSION_RE.search(url or "")
    if m:
        digits = m.group(1).replace("-", "")
        return f"{digits[:10]}-{digits[10:12]}-{digits[12:]}"
    return ""


def _dedup_key(url: str) -> str:
    acc = accession_from_url(url)
    if acc:
        return "acc:" + acc
    return "url:" + (url or "").strip().lower().rstrip("/")


class CoiDatabase:
    """Thread-safe wrapper around the SQLite store."""

    def __init__(self, path: str = DEFAULT_DB):
        self.path = path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # --- deals -------------------------------------------------------------

    def upsert_deal(self, deal: DealInput, source: str,
                    source_detail: str = "", form_type: str = "",
                    cik: str = "", accession: str = "") -> tuple[int, bool]:
        """Insert a deal if unseen; returns (deal_id, created)."""
        if not (deal.url or "").strip():
            raise ValueError("Deal has no URL")
        key = _dedup_key(deal.url)
        acc = accession or accession_from_url(deal.url)
        with self._lock:
            cur = self._conn.execute(
                "SELECT id FROM deals WHERE dedup_key = ?", (key,))
            row = cur.fetchone()
            if row:
                # Enrich blank fields with new information (e.g. a discovered
                # filing later matched to a spreadsheet row with the advisor).
                self._conn.execute(
                    """UPDATE deals SET
                         target_name  = CASE WHEN target_name  = '' THEN ? ELSE target_name  END,
                         acquirer_name= CASE WHEN acquirer_name= '' THEN ? ELSE acquirer_name END,
                         advisor_code = CASE WHEN advisor_code = '' THEN ? ELSE advisor_code END,
                         date_announced=CASE WHEN date_announced='' THEN ? ELSE date_announced END
                       WHERE id = ?""",
                    (deal.target_name, deal.acquirer_name, deal.advisor_code,
                     deal.date_announced, row["id"]))
                self._conn.commit()
                return row["id"], False
            cur = self._conn.execute(
                """INSERT INTO deals (dedup_key, source, source_detail, row, url,
                                      accession, form_type, cik, date_announced,
                                      target_name, acquirer_name, advisor_code,
                                      added_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (key, source, source_detail, deal.row, deal.url.strip(), acc,
                 form_type, cik, deal.date_announced, deal.target_name,
                 deal.acquirer_name, deal.advisor_code,
                 time.strftime("%Y-%m-%d %H:%M:%S")))
            self._conn.commit()
            return cur.lastrowid, True

    def upsert_many(self, deals: Iterable[DealInput], source: str,
                    source_detail: str = "") -> Dict[str, int]:
        created = existing = 0
        for deal in deals:
            if not (deal.url or "").strip():
                continue
            _, was_created = self.upsert_deal(
                deal, source, source_detail,
                form_type=str(deal.extra.get("form_type", "")),
                cik=str(deal.extra.get("cik", "")),
                accession=str(deal.extra.get("accession", "")))
            created += was_created
            existing += (not was_created)
        return {"created": created, "existing": existing}

    def deal_inputs(self, only_pending: bool = False,
                    limit: Optional[int] = None) -> List[DealInput]:
        """All deals (optionally only those without an 'ok' result)."""
        sql = """SELECT d.* FROM deals d
                 LEFT JOIN results r ON r.deal_id = d.id
                 {where} ORDER BY d.id"""
        sql = sql.format(where="WHERE r.deal_id IS NULL OR r.status != 'ok'"
                         if only_pending else "")
        if limit:
            sql += f" LIMIT {int(limit)}"
        with self._lock:
            rows = self._conn.execute(sql).fetchall()
        return [self._to_input(r) for r in rows]

    @staticmethod
    def _to_input(r: sqlite3.Row) -> DealInput:
        return DealInput(
            row=r["id"], url=r["url"], target_name=r["target_name"],
            acquirer_name=r["acquirer_name"], date_announced=r["date_announced"],
            advisor_code=r["advisor_code"],
            extra={"db_id": r["id"], "source": r["source"],
                   "form_type": r["form_type"], "accession": r["accession"]})

    # --- results ------------------------------------------------------------

    def record_result(self, result: DealResult, ruleset: str = "") -> None:
        deal_id = result.deal.extra.get("db_id")
        if deal_id is None:
            deal_id, _ = self.upsert_deal(result.deal, source="manual")
        card = result.card
        analysis = json.dumps(card.to_dict()) if card else ""
        with self._lock:
            self._conn.execute(
                """INSERT INTO results (deal_id, status, ruleset, scored_at,
                       fees, ties, coi, confidence, flags, bank,
                       bank_resolution, resolved_url, error, description,
                       analysis_json)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(deal_id) DO UPDATE SET
                       status=excluded.status, ruleset=excluded.ruleset,
                       scored_at=excluded.scored_at, fees=excluded.fees,
                       ties=excluded.ties, coi=excluded.coi,
                       confidence=excluded.confidence, flags=excluded.flags,
                       bank=excluded.bank,
                       bank_resolution=excluded.bank_resolution,
                       resolved_url=excluded.resolved_url,
                       error=excluded.error, description=excluded.description,
                       analysis_json=excluded.analysis_json""",
                (deal_id, result.status, ruleset,
                 time.strftime("%Y-%m-%d %H:%M:%S"),
                 card.fees_score if card else None,
                 card.ties_score if card else None,
                 card.coi_score if card else None,
                 card.confidence if card else "",
                 ",".join(card.flags) if card else "",
                 card.bank_name if card else "",
                 card.bank_resolution if card else "",
                 result.resolved_url, result.error,
                 card.description() if card else "",
                 analysis))
            self._conn.commit()

    def results(self) -> List[dict]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT d.*, r.status AS r_status, r.ruleset, r.scored_at,
                          r.fees, r.ties, r.coi, r.confidence, r.flags,
                          r.bank, r.bank_resolution, r.resolved_url,
                          r.error, r.description, r.analysis_json
                   FROM deals d LEFT JOIN results r ON r.deal_id = d.id
                   ORDER BY d.id""").fetchall()
        return [dict(r) for r in rows]

    def stats(self) -> dict:
        with self._lock:
            def one(sql):
                return self._conn.execute(sql).fetchone()[0]
            return {
                "deals": one("SELECT COUNT(*) FROM deals"),
                "from_spreadsheet": one(
                    "SELECT COUNT(*) FROM deals WHERE source='spreadsheet'"),
                "from_discovery": one(
                    "SELECT COUNT(*) FROM deals WHERE source='discovery'"),
                "scored": one("SELECT COUNT(*) FROM results WHERE status='ok'"),
                "errors": one("SELECT COUNT(*) FROM results WHERE status='error'"),
                "mean_coi": self._conn.execute(
                    "SELECT AVG(coi) FROM results WHERE coi IS NOT NULL"
                ).fetchone()[0],
            }
