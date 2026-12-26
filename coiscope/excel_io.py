"""Spreadsheet input/output.

Input: a deal list in ``.xlsx``, ``.xls`` or ``.csv`` form. Column headers
are matched tolerantly, so the sample-construction spreadsheets used in the
underlying research project (``seclink``, ``date_announced``,
``target_name``, ``acquirer_name``, ``target_FO_advisor`` …) load without
modification, as do reasonable variations.

Output: a scored workbook containing every input column followed by the
scores, per-sub-item indicators, verbatim evidence quotes, confidence and
flags — plus a ``Run Info`` sheet recording tool version, rule-set version
and scoring options for reproducibility.
"""

from __future__ import annotations

import csv
import datetime as _dt
import io
import os
import re
from typing import Dict, List, Optional, Sequence

import openpyxl
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .pipeline import DealInput, DealResult


def _xlsx_safe(value):
    """Strip control characters that are illegal in XLSX cell values.

    Old EDGAR filings occasionally leak control bytes into extracted text;
    openpyxl raises on them, which must never break an export.
    """
    if isinstance(value, str):
        return ILLEGAL_CHARACTERS_RE.sub("", value)
    return value


class InputError(Exception):
    pass


# --------------------------------------------------------------------------
# Header detection
# --------------------------------------------------------------------------

def _norm_header(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


_HEADER_SYNONYMS: Dict[str, Sequence[str]] = {
    "url": ("seclink", "seclink1", "link", "url", "filingurl", "securl",
            "edgarlink", "filinglink", "linktofiling"),
    "url2": ("seclink2", "link2", "url2", "alternativelink", "secondlink"),
    "date_announced": ("dateannounced", "announcementdate", "anndate",
                       "dateann", "announced", "date"),
    "target_name": ("targetname", "target", "targetcompany", "company",
                    "companyname"),
    "acquirer_name": ("acquirername", "acquirorname", "acquirer", "acquiror",
                      "buyer", "bidder"),
    "advisor_code": ("targetfoadvisor", "foadvisor", "advisor", "adviser",
                     "fairnessopinionprovider", "foprovider", "bank",
                     "investmentbank", "targetadvisor"),
    "acquirer_advisor": ("acquirorfoadvisor", "acquirerfoadvisor",
                         "acquirorfo", "acquirerfo"),
    "target_advisors": ("targetadvisors",),
}


def _map_headers(headers: List[str]) -> Dict[str, int]:
    mapping: Dict[str, int] = {}
    normed = [_norm_header(h) for h in headers]
    for field, synonyms in _HEADER_SYNONYMS.items():
        for i, h in enumerate(normed):
            if h in synonyms and field not in mapping and i not in mapping.values():
                mapping[field] = i
                break
    # Deal lists often carry two link columns (e.g. "seclink" and "SEClink",
    # identical once normalised): collect every link-like column, in order,
    # as url / url2 / url3 …
    link_cols = [i for i, h in enumerate(normed) if "link" in h or "url" in h]
    for n, i in enumerate(link_cols):
        key = "url" if n == 0 else f"url{n + 1}"
        mapping[key] = i
    if "url" not in mapping:
        raise InputError(
            "Could not find a link column. Expected a header such as "
            "'seclink', 'SEClink', 'link' or 'url'.")
    return mapping


# --------------------------------------------------------------------------
# Readers
# --------------------------------------------------------------------------

def _rows_from_xlsx(data: bytes) -> List[List[object]]:
    # Full (non read-only) load: read-only mode drops cells in some
    # converter-produced workbooks, and only the full model exposes
    # hyperlink targets (deal lists sometimes store the EDGAR link as a
    # hyperlink with empty display text).
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    ws = wb.worksheets[0]
    rows: List[List[object]] = []
    for row in ws.iter_rows():
        values = []
        for cell in row:
            value = cell.value
            if (value is None or str(value).strip() == "") and cell.hyperlink:
                value = cell.hyperlink.target
            values.append(value)
        rows.append(values)
    return rows


def _rows_from_xls(data: bytes) -> List[List[object]]:
    try:
        import xlrd  # optional dependency, needed for legacy .xls only
    except ImportError as err:
        raise InputError(
            "Reading legacy .xls files requires the 'xlrd' package "
            "(pip install xlrd), or re-save the file as .xlsx.") from err
    book = xlrd.open_workbook(file_contents=data)
    sheet = book.sheet_by_index(0)
    rows = []
    for r in range(sheet.nrows):
        row = []
        for c in range(sheet.ncols):
            cell = sheet.cell(r, c)
            if cell.ctype == xlrd.XL_CELL_DATE:
                try:
                    row.append(_dt.datetime(
                        *xlrd.xldate_as_tuple(cell.value, book.datemode)))
                except Exception:
                    row.append(cell.value)
            else:
                row.append(cell.value)
        rows.append(row)
    return rows


def _rows_from_csv(data: bytes) -> List[List[object]]:
    text = data.decode("utf-8-sig", errors="replace")
    dialect = csv.excel
    if text.strip():
        # Only real field separators: left to itself the sniffer takes the
        # ":" or "/" of the links for one when the list has a single column.
        try:
            dialect = csv.Sniffer().sniff(text[:4000], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
    return [row for row in csv.reader(io.StringIO(text), dialect)]


def read_deals(path_or_bytes, filename: str = "") -> List[DealInput]:
    """Load a deal list from a path or raw bytes."""
    if isinstance(path_or_bytes, (bytes, bytearray)):
        data = bytes(path_or_bytes)
        name = filename
    else:
        name = str(path_or_bytes)
        with open(name, "rb") as fh:
            data = fh.read()

    ext = os.path.splitext(name.lower())[1]
    if ext in (".xlsx", ".xlsm", ".xltx"):
        rows = _rows_from_xlsx(data)
    elif ext == ".xls":
        rows = _rows_from_xls(data)
    elif ext in (".csv", ".tsv", ".txt"):
        rows = _rows_from_csv(data)
    elif data[:4] == b"PK\x03\x04":
        rows = _rows_from_xlsx(data)
    elif data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        rows = _rows_from_xls(data)
    else:
        rows = _rows_from_csv(data)

    if not rows:
        raise InputError("The input file is empty.")

    headers = [str(h) if h is not None else "" for h in rows[0]]
    mapping = _map_headers(headers)

    def cell(row: List[object], field: str) -> str:
        idx = mapping.get(field)
        if idx is None or idx >= len(row) or row[idx] is None:
            return ""
        value = row[idx]
        if isinstance(value, _dt.datetime):
            return value.date().isoformat()
        return str(value).strip()

    url_fields = sorted(k for k in mapping if k.startswith("url"))
    deals: List[DealInput] = []
    for r, row in enumerate(rows[1:], start=2):
        row = list(row)
        url = ""
        for field in url_fields:
            candidate = cell(row, field)
            if candidate.lower() in ("none", "na", "n/a", "-"):
                candidate = ""
            if candidate:
                url = candidate
                break
        deals.append(DealInput(
            row=r,
            url=url,
            target_name=cell(row, "target_name"),
            acquirer_name=cell(row, "acquirer_name"),
            date_announced=cell(row, "date_announced"),
            advisor_code=cell(row, "advisor_code"),
            extra={headers[i]: ("" if v is None else str(v))
                   for i, v in enumerate(row) if i < len(headers)},
        ))
    return deals


# --------------------------------------------------------------------------
# Writer
# --------------------------------------------------------------------------

_HEADER_FILL = PatternFill("solid", fgColor="1E293B")
_HEADER_FONT = Font(color="FFFFFF", bold=True, size=10)
_CONF_FILL = {
    "high": PatternFill("solid", fgColor="DCFCE7"),
    "medium": PatternFill("solid", fgColor="FEF9C3"),
    "low": PatternFill("solid", fgColor="FEE2E2"),
}

_OUTPUT_COLUMNS = [
    ("Row", 6), ("Source", 11), ("Form", 10), ("Accession", 20),
    ("Date announced", 13), ("Target", 30), ("Acquirer", 30),
    ("FO advisor (input)", 16), ("Bank identified", 20), ("Bank match", 11),
    ("COI_Contingent_Fees", 12), ("Fees: amount", 9), ("Fees: structure", 9),
    ("Fees: ratio determinable", 9),
    ("COI_Material_Ties", 12), ("Ties: prior detail", 9), ("Ties: past fees", 9),
    ("Ties: future", 9),
    ("COI_score (0-1)", 11),
    ("Confidence", 11), ("Flags", 26),
    ("Description", 70),
    ("Fee evidence", 60), ("Ties evidence", 60),
    ("Opinion section found", 10), ("Status", 9), ("Error", 30),
    ("Rule set", 11), ("Scored at", 17),
    ("Filing URL (resolved)", 45),
]

# 1-based position of the cell that is coloured by confidence.
_CONFIDENCE_COLUMN = 1 + [title for title, _ in _OUTPUT_COLUMNS].index("Confidence")


def _yesno(value: Optional[bool]) -> str:
    if value is None:
        return ""
    return "yes" if value else "no"


def _evidence_text(item_dict: Optional[dict]) -> str:
    if not item_dict:
        return ""
    parts = []
    for e in item_dict.get("evidence", []):
        where = ", ".join(x for x in (e.get("section"), e.get("page")) if x)
        tag = f"[{e['sub_item']}" + (f" · {where}" if where else "") + "]"
        parts.append(f"{tag} “{e['quote']}”")
    for n in item_dict.get("notes", []):
        parts.append(f"(note: {n})")
    return "\n".join(parts)


def _result_to_rowdict(result: DealResult) -> dict:
    deal = result.deal
    return {
        "row": deal.row, "date": deal.date_announced,
        "target": deal.target_name, "acquirer": deal.acquirer_name,
        "advisor_code": deal.advisor_code,
        "source": str(deal.extra.get("source", "spreadsheet")),
        "form": str(deal.extra.get("form_type", "")),
        "accession": str(deal.extra.get("accession", "")),
        "analysis": result.card.to_dict() if result.card else None,
        "status": result.status, "error": result.error,
        "resolved_url": result.resolved_url,
        "ruleset": "", "scored_at": "",
    }


def db_row_to_rowdict(row: dict) -> dict:
    """Convert a :meth:`coiscope.db.CoiDatabase.results` row for export."""
    import json as _json
    analysis = None
    if row.get("analysis_json"):
        try:
            analysis = _json.loads(row["analysis_json"])
        except (ValueError, TypeError):
            analysis = None
    return {
        "row": row.get("id"), "date": row.get("date_announced") or "",
        "target": row.get("target_name") or "",
        "acquirer": row.get("acquirer_name") or "",
        "advisor_code": row.get("advisor_code") or "",
        "source": row.get("source") or "",
        "form": row.get("form_type") or "",
        "accession": row.get("accession") or "",
        "analysis": analysis,
        "status": row.get("r_status") or "pending",
        "error": row.get("error") or "",
        "resolved_url": row.get("resolved_url") or row.get("url") or "",
        "ruleset": row.get("ruleset") or "",
        "scored_at": row.get("scored_at") or "",
    }


def write_results(path: str, results: List[DealResult], manifest: dict) -> str:
    return write_rowdicts(path, [_result_to_rowdict(r) for r in results], manifest)


def write_rowdicts(path: str, rows: List[dict], manifest: dict) -> str:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Scores"

    for col, (title, width) in enumerate(_OUTPUT_COLUMNS, start=1):
        c = ws.cell(row=1, column=col, value=title)
        c.fill = _HEADER_FILL
        c.font = _HEADER_FONT
        c.alignment = Alignment(vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(col)].width = width
    ws.freeze_panes = "A2"
    ws.row_dimensions[1].height = 30

    for r, rd in enumerate(rows, start=2):
        a = rd.get("analysis")
        fees = a["fees"] if a else None
        ties = a["ties"] if a else None
        values = [
            rd.get("row"), rd.get("source"), rd.get("form"), rd.get("accession"),
            rd.get("date"), rd.get("target"), rd.get("acquirer"),
            rd.get("advisor_code"),
            a["bank"]["name"] if a else "",
            a["bank"]["resolution"] if a else "",
            a["scores"]["COI_Contingent_Fees"] if a else "",
            _yesno(fees["sub_items"].get("AMOUNT") if fees else None),
            _yesno(fees["sub_items"].get("STRUCTURE") if fees else None),
            _yesno(fees["sub_items"].get("RATIO") if fees else None),
            a["scores"]["COI_Material_Ties"] if a else "",
            _yesno(ties["sub_items"].get("PRIOR_DETAIL") if ties else None),
            _yesno(ties["sub_items"].get("PAST_FEES") if ties else None),
            _yesno(ties["sub_items"].get("FUTURE") if ties else None),
            a["scores"]["COI_score"] if a else "",
            a["confidence"] if a else "",
            ", ".join(a["flags"]) if a else "",
            a.get("description", "") if a else "",
            _evidence_text(fees),
            _evidence_text(ties),
            _yesno(a["opinion_section_found"]) if a else "",
            rd.get("status"),
            rd.get("error"),
            rd.get("ruleset"),
            rd.get("scored_at"),
            rd.get("resolved_url"),
        ]
        for col, value in enumerate(values, start=1):
            cell = ws.cell(row=r, column=col, value=_xlsx_safe(value))
            if _OUTPUT_COLUMNS[col - 1][0] in ("Fee evidence", "Ties evidence",
                                               "Description"):
                cell.alignment = Alignment(wrap_text=True, vertical="top")
            else:
                cell.alignment = Alignment(vertical="top")
        conf = a["confidence"] if a else ""
        if conf in _CONF_FILL:
            ws.cell(row=r, column=_CONFIDENCE_COLUMN).fill = _CONF_FILL[conf]

    info = wb.create_sheet("Run Info")
    info.column_dimensions["A"].width = 28
    info.column_dimensions["B"].width = 60
    info_rows = [("Tool", f"{manifest.get('tool', 'COIScope')} v{manifest.get('version', '')}"),
                 ("Rule set", manifest.get("ruleset", "")),
                 ("Timestamp", manifest.get("timestamp", "")),
                 ("Deals in export", str(len(rows))),
                 ("Scored ok", str(sum(1 for x in rows if x.get("status") == "ok"))),
                 ("Errors", str(sum(1 for x in rows if x.get("status") == "error"))),
                 ("Skipped / pending", str(sum(1 for x in rows if x.get("status") in ("skipped", "pending"))))]
    for k, v in (manifest.get("scoring_options") or {}).items():
        info_rows.append((f"Option: {k}", str(v)))
    info_rows.append(("Note", "Scores follow the two-item COI coding scheme "
                              "(each 0-3; composite = sum/6). Every score is "
                              "backed by the quoted evidence in this sheet; "
                              "rows with medium/low confidence or flags deserve "
                              "manual review."))
    for r, (k, v) in enumerate(info_rows, start=1):
        info.cell(row=r, column=1, value=_xlsx_safe(k)).font = Font(bold=True)
        info.cell(row=r, column=2, value=_xlsx_safe(v)).alignment = \
            Alignment(wrap_text=True)

    wb.save(path)
    return path


def export_database(path: str, db, manifest: dict,
                    only_scored: bool = False) -> str:
    """Export the accumulated database (spreadsheet + discovered deals)."""
    rows = [db_row_to_rowdict(r) for r in db.results()]
    if only_scored:
        rows = [r for r in rows if r["status"] == "ok"]
    return write_rowdicts(path, rows, manifest)
