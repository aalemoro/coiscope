"""Locating fairness-opinion and COI passages inside long merger filings.

A definitive merger proxy commonly runs to 150+ pages; the passages relevant
to COI scoring are (i) the "Opinion of the Financial Advisor" section and
(ii) fee / relationship paragraphs that sometimes live outside it (e.g.
Item 5 of a Schedule 14D-9, "Fees and Expenses", or the background section).

Strategy, in order of preference:

1. locate opinion-section headings and collect their paragraphs;
2. wherever they sit, collect paragraphs matching strong COI anchors
   (fee-agreement sentences, ordinary-course/relationship boilerplate),
   including the profiled bank's house anchors;
3. fall back to a whole-document anchor scan when no heading is found.

The result records *where* passages came from, which feeds the confidence
grade of the final scores.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from .textutils import Document
from .banks import BankProfile


_HEADING_MAX_LEN = 140

_OPINION_HEADING = re.compile(
    r"^(?:item\s+\d+[.:\s-]{0,6})?"
    r"(?:summary of |annex [a-z][.:\s-]{0,4})?"
    r"opinion[s]? of (?:the |its |our |company'?s? )?"
    r"(?:financial advisor|[A-Z][\w.,&' -]{2,70})"
    r"|^fairness opinion[s]?(?: of [\w.,&' -]{2,70})?"
    r"|^opinion of the board'?s? financial advisor",
    re.IGNORECASE,
)

_SC14D9_ITEM4 = re.compile(r"^item\s*4[.:\s-]", re.IGNORECASE)
_SC14D9_ITEM5 = re.compile(
    r"^item\s*5[.:\s-]|^persons?/assets,? retained", re.IGNORECASE)
_FEES_HEADING = re.compile(
    r"^(?:fees? and expenses|miscellaneous|financial advisor)$"
    r"|^(?:professional )?fees? paid to [\w.,&' -]{2,60}$"
    r"|^compensation of (?:the )?financial advisor", re.IGNORECASE)

# Strong COI anchors, bank-agnostic.
FEE_ANCHOR = re.compile(
    r"(?:has|have) agreed to pay|agreed to pay [A-Z]"
    r"|as compensation for its services"
    r"|for (?:its |their )?services rendered|entitled to (?:receive )?a fee"
    r"|became entitled to a fee|engagement letter|letter agreement"
    r"|fee (?:of|in the amount of) \$|fee arrangements?|fees? payable"
    r"|portion of the fees?|opinion fee|fee for (?:delivering|rendering)"
    r"|(?:will|shall) pay [^.]{0,60}?fee|compensation payable"
    r"|paid in connection with the fairness opinion"
    r"|retained [A-Z][\w.,&' -]{2,60} (?:to act )?as [^.]{0,40}financial advisor",
    re.IGNORECASE,
)
TIES_ANCHOR = re.compile(
    r"in the ordinary course of|material relationship|actively trades?"
    r"|(?:has|have|had|having) (?:in the past |previously |from time to time )?provided"
    r"[^.]{0,80}services|banking [^.]{0,30}relationship|acted as (?:an? |the )?underwriter"
    r"|may (?:in the future )?provide|long or short position"
    r"|(?:performed|rendered) [^.]{0,60}?(?:investment banking|advisory|financial) services",
    re.IGNORECASE,
)


_CORP_SUFFIX = re.compile(r"\b(?:Inc|Corp|Co|Ltd|L\.?P|LLC|LLP|N\.?A)\.$")


def _is_heading_like(text: str) -> bool:
    if len(text) > _HEADING_MAX_LEN or len(text) < 4:
        return False
    if text.endswith((";", ":")):
        return False
    if (text.endswith(".") and not _CORP_SUFFIX.search(text)
            and not text.rstrip(".:;").isupper()):
        return False
    words = text.split()
    if not words:
        return False
    caps = sum(1 for w in words if w[:1].isupper() or not w[:1].isalpha())
    return text.isupper() or caps / len(words) >= 0.6


@dataclass
class Section:
    title: str
    start_par: int
    end_par: int
    kind: str  # "opinion" | "item5" | "fees" | "anchor-fallback"


@dataclass
class LocatedPassages:
    sections: List[Section] = field(default_factory=list)
    # (paragraph_index, text) for the two detector families
    fee_passages: List[Tuple[int, str]] = field(default_factory=list)
    ties_passages: List[Tuple[int, str]] = field(default_factory=list)
    opinion_section_found: bool = False
    used_fallback: bool = False

    def context_paragraph_indices(self) -> List[int]:
        seen = {i for i, _ in self.fee_passages} | {i for i, _ in self.ties_passages}
        return sorted(seen)


def _find_headings(doc: Document) -> List[Tuple[int, str, str]]:
    """Return (paragraph_index, kind, title) for recognised headings."""
    headings = []
    for p in doc.paragraphs:
        t = p.text.strip()
        if not _is_heading_like(t):
            continue
        if _OPINION_HEADING.search(t):
            headings.append((p.index, "opinion", t))
        elif _SC14D9_ITEM5.search(t):
            headings.append((p.index, "item5", t))
        elif _SC14D9_ITEM4.search(t):
            headings.append((p.index, "item4", t))
        elif _FEES_HEADING.search(t):
            headings.append((p.index, "fees", t))
        elif len(t) <= _HEADING_MAX_LEN:
            headings.append((p.index, "other", t))
    return headings


def _section_bounds(headings: List[Tuple[int, str, str]], n_paragraphs: int,
                    idx: int, max_paragraphs: int = 160) -> Tuple[int, int]:
    start = headings[idx][0]
    end = min(start + max_paragraphs, n_paragraphs)
    for j in range(idx + 1, len(headings)):
        h_par, kind, title = headings[j]
        if h_par > start and kind in {"opinion", "item4", "item5", "fees", "other"}:
            # Skip immediate sub-headings living right below the section head.
            if h_par - start >= 2:
                end = min(end, h_par)
                break
    return start, end


def locate(doc: Document, bank: Optional[BankProfile] = None) -> LocatedPassages:
    out = LocatedPassages()
    headings = _find_headings(doc)
    n = len(doc.paragraphs)

    interesting: List[Section] = []
    for i, (par_idx, kind, title) in enumerate(headings):
        if kind in {"opinion", "item5", "fees"}:
            start, end = _section_bounds(headings, n, i)
            interesting.append(Section(title=title, start_par=start,
                                       end_par=end, kind=kind))
            if kind == "opinion":
                out.opinion_section_found = True
    out.sections = interesting

    bank_rx = bank.alias_regex() if bank and bank.key != "GENERIC" else None

    def consider(par_idx: int, text: str) -> None:
        is_fee = bool(FEE_ANCHOR.search(text))
        is_ties = bool(TIES_ANCHOR.search(text))
        if bank_rx is not None and not (is_fee or is_ties):
            # Bank-name paragraphs inside an opinion section may still hold
            # signature language worth scanning.
            if bank_rx.search(text) and bank.signature_hits(text):
                is_fee = is_ties = True
        if is_fee:
            out.fee_passages.append((par_idx, text))
        if is_ties:
            out.ties_passages.append((par_idx, text))

    # Pass 1: inside interesting sections.
    covered = set()
    for sec in interesting:
        for p in doc.paragraphs[sec.start_par:sec.end_par]:
            covered.add(p.index)
            consider(p.index, p.text)

    # Pass 2: whole-document anchor scan for what sections missed
    # (fee paragraphs frequently sit in "Fees and Expenses" or the letter
    # itself outside the located sections).
    for p in doc.paragraphs:
        if p.index in covered:
            continue
        text = p.text
        if FEE_ANCHOR.search(text) or TIES_ANCHOR.search(text):
            if bank_rx is None or bank_rx.search(text) or len(interesting) == 0 \
               or _near_bank_mention(doc, p.index, bank_rx):
                consider(p.index, text)

    if not interesting:
        out.used_fallback = True

    # De-duplicate while keeping order.
    out.fee_passages = _dedupe(out.fee_passages)
    out.ties_passages = _dedupe(out.ties_passages)
    return out


def _near_bank_mention(doc: Document, par_idx: int, bank_rx,
                       window: int = 3) -> bool:
    lo = max(0, par_idx - window)
    hi = min(len(doc.paragraphs), par_idx + window + 1)
    return any(bank_rx.search(doc.paragraphs[i].text) for i in range(lo, hi))


def _dedupe(passages: List[Tuple[int, str]]) -> List[Tuple[int, str]]:
    seen = set()
    out = []
    for idx, text in passages:
        if idx not in seen:
            seen.add(idx)
            out.append((idx, text))
    return out
