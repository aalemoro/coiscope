"""Application backend.

A dependency-free HTTP layer (standard library only) exposing the COIScope
pipeline to the single-page interface in ``web/``. It powers both:

* ``coiscope gui``   — the desktop app (the same UI in a native window);
* ``coiscope serve`` — the optional browser interface.

Everything is backed by the persistent SQLite database: spreadsheet deals,
autonomously discovered filings and all results accumulate across sessions
and are deduplicated by EDGAR accession number. The server binds strictly
to localhost; all data stays on the researcher's machine.
"""

from __future__ import annotations

import io
import json
import os
import tempfile
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import List, Optional

from . import RULESET_VERSION, __version__
from .config import Config
from .db import CoiDatabase, DEFAULT_DB
from .discovery import DiscoveryQuery, discover_into_db, DEFAULT_FORMS, OPTIONAL_FORMS
from .excel_io import read_deals, export_database, InputError
from .pipeline import Pipeline, DealInput, DealResult, BUNDLED_SCHEME
from .validation import validate_benchmarks, compare_to_gold


DEFAULT_PORT = 8477
_WEB_DIR = os.path.join(os.path.dirname(__file__), "web")


class AppState:
    """All mutable server state, guarded by a single lock.

    The database is opened lazily (on server creation, not module import)
    so that importing :mod:`coiscope.server` has no side effects.
    """

    def __init__(self, config: Optional[Config] = None,
                 db_path: Optional[str] = DEFAULT_DB):
        self.lock = threading.RLock()
        self.config = config or Config()
        self.db = CoiDatabase(db_path) if db_path else None
        self.running = False           # an analysis run is in progress
        self.discovering = False       # a discovery sweep is in progress
        self.stop_requested = False
        self.progress_done = 0
        self.progress_total = 0
        self.current_deal: str = ""
        self.recent_log: List[str] = []
        self.run_started: str = ""
        self.last_upload: str = ""

    def log(self, message: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        self.recent_log.append(f"[{stamp}] {message}")
        if len(self.recent_log) > 500:
            self.recent_log = self.recent_log[-500:]


STATE = AppState(db_path=None)  # initialised for real by make_server()


def _demo_deals() -> List[DealInput]:
    cases = [
        ("salary_com_2010.txt", "Salary.com, Inc.", "Kenexa Corp.", "2010-08-31", "STIFEL"),
        ("illuminet_2001.txt", "Illuminet Holdings, Inc.", "VeriSign, Inc.", "2001-09-24", "ROBERTSON-STEPHENS"),
        ("biologic_2006.txt", "Bio-Logic Systems Corp.", "Natus Medical Inc.", "2005-10-17", "DRESNER"),
        ("dianon_2002.txt", "Dianon Systems, Inc.", "LabCorp", "2002-05-08", "JPM"),
        ("raytel_2002.txt", "Raytel Medical Corp.", "SHL Telemedicine", "2002-04-03", "HOULIHAN-LOKEY"),
        ("morgan_stanley_template.txt", "Template Co. (synthetic)", "Parent Inc.", "2011-06-20", "MORGAN-STANLEY"),
        ("guilford_2004_prelim.txt", "Guilford Mills, Inc.", "Cerberus", "2004-02-27", "GS"),
    ]
    return [DealInput(row=i + 2, url=BUNDLED_SCHEME + f, target_name=t,
                      acquirer_name=a, date_announced=d, advisor_code=c)
            for i, (f, t, a, d, c) in enumerate(cases)]


# ---------------------------------------------------------------------------
# Background workers
# ---------------------------------------------------------------------------

def _run_batch(state: AppState, only_pending: bool, limit: Optional[int]) -> None:
    with state.lock:
        deals = state.db.deal_inputs(only_pending=only_pending)
        if limit:
            deals = deals[: int(limit)]
        state.running = True
        state.stop_requested = False
        state.progress_done = 0
        state.progress_total = len(deals)
        state.run_started = time.strftime("%Y-%m-%d %H:%M:%S")
        pipeline = Pipeline(state.config, db=state.db)
        state.log(f"Run started: {len(deals)} deals, "
                  f"{state.config.parallel_workers} workers, "
                  f"rule set {RULESET_VERSION}.")

    def progress(i: int, total: int, result: DealResult) -> None:
        with state.lock:
            state.progress_done = i
            state.current_deal = result.deal.target_name or result.deal.url
            if result.status == "ok":
                c = result.card
                state.log(f"#{result.deal.row} {result.deal.target_name or '—'} "
                          f"→ fees {c.fees_score}, ties {c.ties_score} "
                          f"({c.confidence}{', ' + ','.join(c.flags) if c.flags else ''})")
            else:
                state.log(f"#{result.deal.row} {result.deal.target_name or '—'} "
                          f"→ {result.status.upper()} {result.error[:140]}")

    try:
        pipeline.run(deals, progress=progress,
                     stop_flag=lambda: state.stop_requested)
    except Exception as err:  # noqa: BLE001
        with state.lock:
            state.log(f"Run aborted: {err}")
    finally:
        with state.lock:
            state.running = False
            state.current_deal = ""
            state.log("Run stopped by user." if state.stop_requested
                      else "Run finished.")


def _run_discovery(state: AppState, query: DiscoveryQuery) -> None:
    with state.lock:
        state.discovering = True
        state.log(f"Discovery started: {query.describe()}")
    try:
        stats = discover_into_db(query, state.db, config=state.config,
                                 progress=lambda m: state.log("EDGAR " + m))
        with state.lock:
            state.log(f"Discovery done — {stats['found']} filings found, "
                      f"{stats['created']} new deals added, "
                      f"{stats['existing']} already known.")
    except Exception as err:  # noqa: BLE001
        with state.lock:
            state.log(f"Discovery failed: {err}")
    finally:
        with state.lock:
            state.discovering = False


# ---------------------------------------------------------------------------
# HTTP layer
# ---------------------------------------------------------------------------

def _result_row(r: dict) -> dict:
    return {
        "id": r["id"],
        "date": r["date_announced"],
        "target": r["target_name"],
        "acquirer": r["acquirer_name"],
        "advisor": r["advisor_code"],
        "source": r["source"],
        "form": r["form_type"],
        "status": r["r_status"] or "pending",
        "error": r["error"] or "",
        "url": r["resolved_url"] or r["url"],
        "bank": r["bank"] or "",
        "bank_match": r["bank_resolution"] or "",
        "fees": r["fees"], "ties": r["ties"], "coi": r["coi"],
        "confidence": r["confidence"] or "",
        "flags": (r["flags"] or "").split(",") if r["flags"] else [],
        "description": r["description"] or "",
    }


class Handler(BaseHTTPRequestHandler):
    server_version = f"COIScope/{__version__}"

    # --- plumbing ----------------------------------------------------------

    def _send(self, code: int, body: bytes, ctype: str,
              extra_headers: Optional[dict] = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, payload, code: int = 200) -> None:
        self._send(code, json.dumps(payload).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    def log_message(self, fmt, *args):  # quiet request logging
        pass

    def _static(self, name: str, ctype: str) -> None:
        path = os.path.join(_WEB_DIR, name)
        if not os.path.exists(path):
            self._send(404, b"not found", "text/plain")
            return
        with open(path, "rb") as fh:
            self._send(200, fh.read(), ctype)

    # --- GET routes -----------------------------------------------------------

    def do_GET(self):  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        q = urllib.parse.parse_qs(parsed.query)
        s = STATE

        if path in ("/", "/index.html"):
            self._static("index.html", "text/html; charset=utf-8")
        elif path == "/logo.svg":
            self._static("logo.svg", "image/svg+xml")
        elif path == "/api/state":
            with s.lock:
                self._json({
                    "version": __version__, "ruleset": RULESET_VERSION,
                    "config": {
                        "contact": s.config.contact,
                        "requests_per_second": s.config.requests_per_second,
                        "parallel_workers": s.config.parallel_workers,
                        "count_unquantified_past_fees":
                            s.config.count_unquantified_past_fees,
                        "percentage_counts_as_amount":
                            s.config.percentage_counts_as_amount,
                        "cache_dir": s.config.cache_dir,
                    },
                    "db": {**s.db.stats(), "path": os.path.abspath(s.db.path)},
                    "forms": {"default": list(DEFAULT_FORMS),
                              "optional": list(OPTIONAL_FORMS)},
                    "run": {"running": s.running,
                            "discovering": s.discovering,
                            "done": s.progress_done,
                            "total": s.progress_total,
                            "started": s.run_started,
                            "current": s.current_deal},
                    "last_upload": s.last_upload,
                })
        elif path == "/api/progress":
            with s.lock:
                self._json({"running": s.running,
                            "discovering": s.discovering,
                            "done": s.progress_done,
                            "total": s.progress_total,
                            "current": s.current_deal,
                            "log": s.recent_log[-80:],
                            "db": s.db.stats()})
        elif path == "/api/results":
            rows = [_result_row(r) for r in s.db.results()]
            self._json({"rows": rows})
        elif path == "/api/deal":
            deal_id = int(q.get("id", ["0"])[0])
            row = next((r for r in s.db.results() if r["id"] == deal_id), None)
            if not row:
                self._json({"error": "not found"}, 404)
                return
            payload = _result_row(row)
            payload["source_detail"] = row["source_detail"]
            payload["accession"] = row["accession"]
            try:
                payload["analysis"] = (json.loads(row["analysis_json"])
                                       if row["analysis_json"] else None)
            except (ValueError, TypeError):
                payload["analysis"] = None
            self._json(payload)
        elif path == "/api/validate":
            results = validate_benchmarks(config=s.config)
            self._json({"results": [r.to_dict() for r in results],
                        "all_passed": all(r.passed for r in results)})
        elif path == "/api/export":
            if not s.db.stats()["deals"]:
                self._json({"error": "The database is empty — load a deal "
                                     "list or run a discovery first."}, 400)
                return
            fd, tmp = tempfile.mkstemp(suffix=".xlsx", prefix="coiscope_")
            os.close(fd)
            try:
                export_database(tmp, s.db,
                                Pipeline(s.config).run_manifest())
                with open(tmp, "rb") as fh:
                    data = fh.read()
            except Exception as err:  # noqa: BLE001 — report, never abort
                self._json({"error": f"Export failed: {err}"}, 500)
                return
            finally:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            fname = time.strftime("COIScope_scores_%Y%m%d_%H%M.xlsx")
            self._send(200, data,
                       "application/vnd.openxmlformats-officedocument"
                       ".spreadsheetml.sheet",
                       {"Content-Disposition": f'attachment; filename="{fname}"'})
        elif path == "/api/export.json":
            payload = {"manifest": Pipeline(s.config).run_manifest(),
                       "deals": s.db.results()}
            fname = time.strftime("COIScope_audit_%Y%m%d_%H%M.json")
            self._send(200, json.dumps(payload, indent=1, default=str).encode(),
                       "application/json",
                       {"Content-Disposition": f'attachment; filename="{fname}"'})
        else:
            self._send(404, b"not found", "text/plain")

    # --- POST routes -------------------------------------------------------------

    def do_POST(self):  # noqa: N802
        path = urllib.parse.urlparse(self.path).path
        s = STATE

        if path == "/api/config":
            data = json.loads(self._body() or b"{}")
            with s.lock:
                cfg = s.config
                cfg.contact = str(data.get("contact", cfg.contact)).strip()
                cfg.requests_per_second = float(
                    data.get("requests_per_second", cfg.requests_per_second))
                cfg.parallel_workers = int(
                    data.get("parallel_workers", cfg.parallel_workers))
                cfg.count_unquantified_past_fees = bool(
                    data.get("count_unquantified_past_fees",
                             cfg.count_unquantified_past_fees))
                cfg.percentage_counts_as_amount = bool(
                    data.get("percentage_counts_as_amount",
                             cfg.percentage_counts_as_amount))
                try:
                    cfg.save()
                except OSError:
                    pass
            self._json({"ok": True})
        elif path == "/api/upload":
            raw = self._body()
            filename = urllib.parse.unquote(
                self.headers.get("X-Filename", "deals.xlsx"))
            try:
                deals = read_deals(raw, filename=filename)
            except InputError as err:
                self._json({"error": str(err)}, 400)
                return
            except Exception as err:  # noqa: BLE001
                self._json({"error": f"Could not read the file: {err}"}, 400)
                return
            stats = s.db.upsert_many(deals, source="spreadsheet",
                                     source_detail=filename)
            with s.lock:
                s.last_upload = filename
                s.log(f"{filename}: {len(deals)} rows read — "
                      f"{stats['created']} new deals, "
                      f"{stats['existing']} already in the database.")
            self._json({"ok": True, "read": len(deals), **stats,
                        "db": s.db.stats()})
        elif path == "/api/demo":
            stats = s.db.upsert_many(_demo_deals(), source="spreadsheet",
                                     source_detail="bundled demo")
            with s.lock:
                s.last_upload = "Bundled demo (benchmark cases)"
                s.log(f"Demo deals merged: {stats['created']} new, "
                      f"{stats['existing']} already present.")
            self._json({"ok": True, **stats, "db": s.db.stats()})
        elif path == "/api/run":
            data = json.loads(self._body() or b"{}")
            with s.lock:
                if s.running:
                    self._json({"error": "A run is already in progress."}, 409)
                    return
            pending = s.db.deal_inputs(only_pending=bool(
                data.get("only_pending", True)))
            if not pending:
                self._json({"error": "Nothing to analyse — load deals or "
                                     "untick 'only pending'."}, 400)
                return
            needs_edgar = any(not d.url.startswith(BUNDLED_SCHEME)
                              for d in pending)
            if needs_edgar and not s.config.contact:
                self._json({"error": "Set your contact e-mail in Settings "
                                     "first — the SEC requires it for "
                                     "automated requests."}, 400)
                return
            limit = data.get("limit")
            threading.Thread(
                target=_run_batch,
                args=(s, bool(data.get("only_pending", True)),
                      int(limit) if limit else None),
                daemon=True).start()
            self._json({"ok": True})
        elif path == "/api/discover":
            data = json.loads(self._body() or b"{}")
            with s.lock:
                if s.discovering:
                    self._json({"error": "A discovery sweep is already "
                                         "running."}, 409)
                    return
                if not s.config.contact:
                    self._json({"error": "Set your contact e-mail in Settings "
                                         "first — the SEC requires it."}, 400)
                    return
            try:
                query = DiscoveryQuery(
                    year_from=int(data["year_from"]),
                    year_to=int(data["year_to"]),
                    forms=[f for f in (data.get("forms") or DEFAULT_FORMS) if f],
                    company_contains=str(data.get("company") or ""),
                    limit=int(data["limit"]) if data.get("limit") else None)
            except (KeyError, ValueError, TypeError):
                self._json({"error": "Invalid discovery parameters."}, 400)
                return
            if query.year_from > query.year_to or not query.forms:
                self._json({"error": "Check the year range and pick at least "
                                     "one form type."}, 400)
                return
            threading.Thread(target=_run_discovery, args=(s, query),
                             daemon=True).start()
            self._json({"ok": True})
        elif path == "/api/stop":
            with s.lock:
                s.stop_requested = True
            self._json({"ok": True})
        elif path == "/api/gold":
            raw = self._body()
            filename = urllib.parse.unquote(
                self.headers.get("X-Filename", "gold.xlsx"))
            try:
                report = _gold_report(raw, filename, s)
            except (InputError, ValueError) as err:
                self._json({"error": str(err)}, 400)
                return
            self._json(report)
        else:
            self._send(404, b"not found", "text/plain")


def _gold_report(raw: bytes, filename: str, state: AppState) -> dict:
    """Compare database scores with a manually coded gold spreadsheet."""
    import openpyxl as _oxl

    wb = _oxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    ws = wb.worksheets[0]
    rows = [[c for c in r] for r in ws.iter_rows(values_only=True)]
    if not rows:
        raise ValueError("Gold file is empty.")
    headers = [str(h or "").strip().lower() for h in rows[0]]

    def col(*needles, exclude=()):
        for i, h in enumerate(headers):
            if any(n in h for n in needles) and not any(x in h for x in exclude):
                return i
        return None

    id_col = col("id", "row")
    target_col = col("target")
    fees_col = col("contingent", "fee")
    ties_col = col("material", "tie")
    if fees_col is None or ties_col is None:
        raise ValueError("Gold file needs human score columns for "
                         "COI_Contingent_Fees and COI_Material_Ties.")

    scored = [r for r in state.db.results() if r["r_status"] == "ok"]
    by_id = {r["id"]: r for r in scored}
    by_target = {(r["target_name"] or "").strip().lower(): r for r in scored}

    pairs_fees, pairs_ties, matched = [], [], 0
    for r in rows[1:]:
        rec = None
        if id_col is not None and r[id_col] is not None:
            try:
                rec = by_id.get(int(r[id_col]))
            except (TypeError, ValueError):
                rec = None
        if rec is None and target_col is not None and r[target_col]:
            rec = by_target.get(str(r[target_col]).strip().lower())
        if rec is None:
            continue
        try:
            hf, ht = int(r[fees_col]), int(r[ties_col])
        except (TypeError, ValueError):
            continue
        matched += 1
        pairs_fees.append((hf, rec["fees"]))
        pairs_ties.append((ht, rec["ties"]))

    if not matched:
        raise ValueError("No gold rows could be matched to scored deals "
                         "(match on an 'id'/'row' or 'target' column).")
    stats = compare_to_gold(pairs_fees, pairs_ties)
    stats["matched_deals"] = matched
    stats["gold_file"] = filename
    return stats


def make_server(port: int = 0, config: Optional[Config] = None,
                db_path: str = DEFAULT_DB) -> ThreadingHTTPServer:
    """Create (but do not start) the HTTP server; port 0 = pick a free one."""
    STATE.__init__(config or Config.load(), db_path=db_path)
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(port: int = DEFAULT_PORT, open_browser: bool = True,
          config: Optional[Config] = None, db_path: str = DEFAULT_DB) -> None:
    httpd = make_server(port=port, config=config, db_path=db_path)
    url = f"http://127.0.0.1:{httpd.server_address[1]}"
    print(f"COIScope v{__version__} — rule set {RULESET_VERSION}")
    print(f"Serving on {url}  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
