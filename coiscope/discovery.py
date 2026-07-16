"""Autonomous discovery of M&A disclosure filings on EDGAR.

Instead of relying only on a hand-built deal list, COIScope can sweep the
official EDGAR **quarterly form indexes** (``full-index/{year}/QTR{n}/form.idx``,
available from 1994 onward) and collect every filing of the form types that
carry fairness-opinion COI disclosures:

* ``DEFM14A``  — definitive merger proxy statements (SEC-reviewed);
* ``SC 14D9``  — tender-offer solicitation/recommendation statements;
* ``PREM14A``  — preliminary merger proxies (optional);
* ``DEFM14C`` / ``SC 13E3`` (optional, going-private transactions).

Each hit is returned as a :class:`~coiscope.pipeline.DealInput` pointing to
the full submission on EDGAR (the pipeline extracts the primary document
automatically) and can be merged into the local database, where the
accession number keeps discovered filings and spreadsheet deals free of
duplicates.

The form index is a fixed-width text file:

    Form Type   Company Name   CIK   Date Filed   File Name

Company-name and date filters run locally after download; indexes are
cached like any other EDGAR document, so re-sweeps are free.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Iterable, List, Optional, Sequence

from .config import Config
from .edgar import EdgarClient, EdgarError
from .pipeline import DealInput


DEFAULT_FORMS = ("DEFM14A", "SC 14D9")
OPTIONAL_FORMS = ("PREM14A", "DEFM14C", "SC 13E3")

_INDEX_URL = "https://www.sec.gov/Archives/edgar/full-index/{year}/QTR{q}/form.idx"


@dataclass
class DiscoveredFiling:
    form_type: str
    company: str
    cik: str
    date_filed: str
    file_name: str            # e.g. edgar/data/1234/0001234567-05-000123.txt

    @property
    def url(self) -> str:
        return "https://www.sec.gov/Archives/" + self.file_name.lstrip("/")

    @property
    def accession(self) -> str:
        m = re.search(r"(\d{10}-\d{2}-\d{6})", self.file_name)
        return m.group(1) if m else ""

    def to_deal(self) -> DealInput:
        return DealInput(
            row=0,
            url=self.url,
            target_name=self.company,
            date_announced=self.date_filed,
            advisor_code="",           # detected from the filing text
            extra={"form_type": self.form_type, "cik": self.cik,
                   "accession": self.accession, "source": "discovery"},
        )


@dataclass
class DiscoveryQuery:
    year_from: int
    year_to: int
    forms: Sequence[str] = DEFAULT_FORMS
    company_contains: str = ""         # case-insensitive substring filter
    limit: Optional[int] = None

    def describe(self) -> str:
        parts = [f"{'/'.join(self.forms)} {self.year_from}-{self.year_to}"]
        if self.company_contains:
            parts.append(f"company~'{self.company_contains}'")
        if self.limit:
            parts.append(f"limit {self.limit}")
        return ", ".join(parts)


def parse_form_index(text: str, forms: Sequence[str]) -> List[DiscoveredFiling]:
    """Parse a quarterly ``form.idx`` file."""
    wanted = {f.upper().replace(" ", "") for f in forms}
    filings: List[DiscoveredFiling] = []
    in_body = False
    for line in text.splitlines():
        if not in_body:
            # The header ends with a dashed rule.
            if line.strip().startswith("---"):
                in_body = True
            continue
        if len(line) < 60:
            continue
        # Fixed-width in modern files, but widths drifted over the years —
        # split on runs of 2+ spaces, which is stable across vintages.
        parts = re.split(r"\s{2,}", line.strip())
        if len(parts) < 5:
            continue
        form, company, cik, date_filed, file_name = (
            parts[0], " ".join(parts[1:-3]), parts[-3], parts[-2], parts[-1])
        if form.upper().replace(" ", "") not in wanted:
            continue
        if not re.match(r"\d{4}-\d{2}-\d{2}$", date_filed):
            continue
        if not file_name.lower().startswith("edgar/"):
            continue
        filings.append(DiscoveredFiling(
            form_type=form, company=company.strip(), cik=cik.strip(),
            date_filed=date_filed, file_name=file_name.strip()))
    return filings


ProgressFn = Callable[[str], None]


def discover(query: DiscoveryQuery, config: Optional[Config] = None,
             progress: Optional[ProgressFn] = None,
             client: Optional[EdgarClient] = None) -> List[DiscoveredFiling]:
    """Sweep the form indexes for the queried period."""
    cfg = config or Config()
    cli = client or EdgarClient(cfg)
    say = progress or (lambda _msg: None)
    found: List[DiscoveredFiling] = []
    needle = query.company_contains.strip().lower()

    for year in range(query.year_from, query.year_to + 1):
        for q in (1, 2, 3, 4):
            url = _INDEX_URL.format(year=year, q=q)
            try:
                text, _ = cli._get(url)
            except EdgarError as err:
                say(f"{year} Q{q}: index not available ({err})")
                continue
            hits = parse_form_index(text, query.forms)
            if needle:
                hits = [h for h in hits if needle in h.company.lower()]
            found.extend(hits)
            say(f"{year} Q{q}: {len(hits)} filings "
                f"({', '.join(query.forms)}) — total {len(found)}")
            if query.limit and len(found) >= query.limit:
                return found[: query.limit]
    return found


def discover_into_db(query: DiscoveryQuery, db, config: Optional[Config] = None,
                     progress: Optional[ProgressFn] = None) -> dict:
    """Run a discovery sweep and merge the results into the database."""
    filings = discover(query, config=config, progress=progress)
    stats = db.upsert_many((f.to_deal() for f in filings),
                           source="discovery", source_detail=query.describe())
    stats["found"] = len(filings)
    return stats
