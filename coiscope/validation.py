"""Benchmark validation.

Two validation modes:

* **Built-in benchmarks** — published example disclosures with known human
  scores (from the coding-instruction appendix of the underlying research
  project) shipped with the package. ``validate_benchmarks()`` must pass
  before results are used; it is also wired into the test suite and the
  web interface.

* **Gold-file validation** — compare a COIScope run against a spreadsheet
  of manually coded deals (columns: an identifier plus human
  ``COI_Contingent_Fees`` / ``COI_Material_Ties``), producing agreement
  rates, off-by-one rates, per-item confusion matrices and Cohen's kappa —
  the statistics a referee will expect.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from .config import Config
from .scoring import score_document, ScoreCard


_BENCH_DIR = os.path.join(os.path.dirname(__file__), "benchmarks")

# name -> (file, advisor_code, expected_fees, expected_ties, provenance)
BENCHMARKS: Dict[str, Tuple[str, str, int, int, str]] = {
    "Salary.com / Stifel Nicolaus Weisel (2010)": (
        "salary_com_2010.txt", "STIFEL", 3, 3,
        "SC 14D-9, coding-appendix example scored 3/3"),
    "Illuminet / Robertson Stephens (2001)": (
        "illuminet_2001.txt", "ROBERTSON-STEPHENS", 1, 1,
        "DEFM14A, coding-appendix example scored 1/1"),
    "Bio-Logic / Dresner (2006)": (
        "biologic_2006.txt", "DRESNER", 3, 1,
        "DEFM14A, coding-appendix example scored fees=3, ties=1"),
}

# Regression fixtures: real filings without published human scores; expected
# values encode the rule set's documented interpretation and guard against
# silent behaviour changes.
REGRESSIONS: Dict[str, Tuple[str, str, int, int, str]] = {
    "Dianon / JPMorgan (2002)": (
        "dianon_2002.txt", "JPM", 2, 1,
        "DEFM14A excerpt; fees: amount + structure but no opinion-fee split "
        "(ratio not determinable) -> 2; ties: general relationships with "
        "unquantified customary fees -> one sub-item -> 1"),
    "Raytel / Houlihan Lokey (2002)": (
        "raytel_2002.txt", "HOULIHAN-LOKEY", 3, 0,
        "DEF 14A excerpt; fee under a 'Professional Fees Paid to' heading with "
        "an of-which opinion split -> 3; no relationship disclosure at all and "
        "the qualifications blurb must not count -> 0"),
    "Morgan Stanley house template (2011 style)": (
        "morgan_stanley_template.txt", "MORGAN-STANLEY", 3, 2,
        "Synthetic document built from the stable Morgan Stanley template: "
        "of-which fee split -> 3; 'two years prior' services with unquantified "
        "fees + future-services sentence -> 2"),
    "Guilford Mills preliminary 14D-9 (2004)": (
        "guilford_2004_prelim.txt", "GS", 0, 0,
        "Real data-quality case: the sample link points to a pre-commencement "
        "press release with no opinion; must score 0/0 with "
        "NO_COI_DISCLOSURE_FOUND rather than hallucinate"),
    "Market America going-private (2002)": (
        "market_america_2002.txt", "WACHOVIA-SEC", 0, 0,
        "False-positive guard: a regulatory fine ('agreed to pay a fine of "
        "$100,000 and disgorgement…') is not an advisory fee, and "
        "'litigation arising in the ordinary course of business' is not a "
        "bank relationship — both must score 0"),
}


@dataclass
class BenchmarkResult:
    name: str
    expected_fees: int
    expected_ties: int
    got_fees: int
    got_ties: int
    passed: bool
    provenance: str
    card: Optional[ScoreCard] = None

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "expected": {"fees": self.expected_fees, "ties": self.expected_ties},
            "got": {"fees": self.got_fees, "ties": self.got_ties},
            "passed": self.passed,
            "provenance": self.provenance,
            "detail": self.card.to_dict() if self.card else None,
        }


def _run_set(cases: Dict[str, Tuple[str, str, int, int, str]],
             config: Optional[Config]) -> List[BenchmarkResult]:
    cfg = config or Config()
    results = []
    for name, (fname, code, exp_fees, exp_ties, prov) in cases.items():
        with open(os.path.join(_BENCH_DIR, fname), encoding="utf-8") as fh:
            raw = fh.read()
        card = score_document(raw, advisor_code=code, config=cfg,
                              content_hint=fname)
        results.append(BenchmarkResult(
            name=name, expected_fees=exp_fees, expected_ties=exp_ties,
            got_fees=card.fees_score, got_ties=card.ties_score,
            passed=(card.fees_score == exp_fees and card.ties_score == exp_ties),
            provenance=prov, card=card))
    return results


def validate_benchmarks(config: Optional[Config] = None,
                        include_regressions: bool = True) -> List[BenchmarkResult]:
    results = _run_set(BENCHMARKS, config)
    if include_regressions:
        results += _run_set(REGRESSIONS, config)
    return results


# --------------------------------------------------------------------------
# Gold-file statistics
# --------------------------------------------------------------------------

@dataclass
class AgreementStats:
    n: int = 0
    exact: int = 0
    within_one: int = 0
    confusion: Dict[Tuple[int, int], int] = field(default_factory=dict)

    def add(self, human: int, machine: int) -> None:
        self.n += 1
        if human == machine:
            self.exact += 1
        if abs(human - machine) <= 1:
            self.within_one += 1
        self.confusion[(human, machine)] = self.confusion.get((human, machine), 0) + 1

    @property
    def exact_rate(self) -> float:
        return self.exact / self.n if self.n else 0.0

    @property
    def within_one_rate(self) -> float:
        return self.within_one / self.n if self.n else 0.0

    def cohens_kappa(self) -> Optional[float]:
        """Unweighted Cohen's kappa between human and machine scores."""
        if not self.n:
            return None
        cats = sorted({c for pair in self.confusion for c in pair})
        po = self.exact / self.n
        pe = 0.0
        for c in cats:
            human_c = sum(v for (h, _), v in self.confusion.items() if h == c)
            machine_c = sum(v for (_, m), v in self.confusion.items() if m == c)
            pe += (human_c / self.n) * (machine_c / self.n)
        if pe >= 1.0:
            return 1.0
        return (po - pe) / (1 - pe)

    def to_dict(self) -> dict:
        return {
            "n": self.n,
            "exact_agreement": round(self.exact_rate, 4),
            "within_one": round(self.within_one_rate, 4),
            "cohens_kappa": (round(k, 4) if (k := self.cohens_kappa()) is not None else None),
            "confusion": {f"{h}->{m}": v for (h, m), v in sorted(self.confusion.items())},
        }


def compare_to_gold(pairs_fees: Sequence[Tuple[int, int]],
                    pairs_ties: Sequence[Tuple[int, int]]) -> dict:
    """``pairs_*`` are (human_score, machine_score) tuples per deal."""
    fees = AgreementStats()
    ties = AgreementStats()
    both = AgreementStats()
    for h, m in pairs_fees:
        fees.add(h, m)
    for h, m in pairs_ties:
        ties.add(h, m)
    for (hf, mf), (ht, mt) in zip(pairs_fees, pairs_ties):
        both.add(hf + ht, mf + mt)
    return {
        "COI_Contingent_Fees": fees.to_dict(),
        "COI_Material_Ties": ties.to_dict(),
        "combined_0_6": both.to_dict(),
    }
