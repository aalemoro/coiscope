"""Combine section location and sub-item detection into deal-level scores."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from . import detectors
from .banks import BankProfile, detect_bank
from .config import Config
from .sections import locate, LocatedPassages
from .textutils import Document, normalise


CONFIDENCE_HIGH = "high"
CONFIDENCE_MEDIUM = "medium"
CONFIDENCE_LOW = "low"


@dataclass
class ScoreCard:
    fees: detectors.ItemResult
    ties: detectors.ItemResult
    bank_key: str
    bank_name: str
    bank_resolution: str
    opinion_section_found: bool
    used_fallback: bool
    sections: List[dict] = field(default_factory=list)
    flags: List[str] = field(default_factory=list)
    confidence: str = CONFIDENCE_LOW

    @property
    def fees_score(self) -> int:
        return self.fees.score

    @property
    def ties_score(self) -> int:
        return self.ties.score

    @property
    def coi_score(self) -> Optional[float]:
        """Composite quality score: (fees + ties) / 6, as in the coding scheme."""
        if self.fees_score == 0 and self.ties_score == 0:
            return None
        return round((self.fees_score + self.ties_score) / 6.0, 4)

    _SUB_LABELS = {
        "AMOUNT": "dollar amount", "STRUCTURE": "fee structure",
        "RATIO": "advisory-to-opinion ratio",
        "PRIOR_DETAIL": "detailed prior relationships",
        "PAST_FEES": "past fees paid", "FUTURE": "future relationships",
    }

    def _item_sentence(self, name: str, item) -> str:
        if item.score == 0:
            return f"{name}: no disclosure found."
        found = [self._SUB_LABELS.get(k, k)
                 for k, v in item.sub_items.items() if v]
        missing = [self._SUB_LABELS.get(k, k)
                   for k, v in item.sub_items.items() if not v]
        where = ""
        for e in item.evidence:
            if e.location:
                where = f" Evidence in {e.location}"
                quote = e.sentence[:110].rstrip()
                where += f' ("{quote}…").' if len(e.sentence) > 110 else f' ("{quote}").'
                break
        body = (f"{name} = {item.score}/3: "
                + (", ".join(found) + " disclosed" if found
                   else "general description only")
                + (f"; not found: {', '.join(missing)}" if missing and found else "")
                + ".")
        return body + where

    def description(self) -> str:
        """Human-readable audit summary of the whole deal analysis."""
        parts = [
            self._item_sentence("COI_Contingent_Fees", self.fees),
            self._item_sentence("COI_Material_Ties", self.ties),
        ]
        bank = f"Fairness-opinion provider: {self.bank_name}"
        if self.bank_resolution != "generic":
            bank += f" (matched via {self.bank_resolution})"
        parts.append(bank + ".")
        if self.sections:
            titles = ", ".join(f"“{s['title']}”" for s in self.sections[:3])
            parts.append(f"Sections analysed: {titles}.")
        elif self.used_fallback:
            parts.append("No opinion heading found; scored from anchor "
                         "paragraphs across the document.")
        if self.flags:
            parts.append("Flags: " + ", ".join(self.flags) + ".")
        parts.append(f"Confidence: {self.confidence}.")
        return " ".join(parts)

    def to_dict(self) -> dict:
        return {
            "bank": {"key": self.bank_key, "name": self.bank_name,
                     "resolution": self.bank_resolution},
            "opinion_section_found": self.opinion_section_found,
            "used_fallback": self.used_fallback,
            "sections": self.sections,
            "fees": self.fees.to_dict(),
            "ties": self.ties.to_dict(),
            "scores": {"COI_Contingent_Fees": self.fees_score,
                       "COI_Material_Ties": self.ties_score,
                       "COI_score": self.coi_score},
            "confidence": self.confidence,
            "flags": self.flags,
            "description": self.description(),
        }


def _grade_confidence(card: ScoreCard, located: LocatedPassages) -> str:
    strong_bank = card.bank_resolution in {"code+text", "text"}
    has_evidence = bool(card.fees.evidence or card.ties.evidence)
    if not has_evidence:
        return CONFIDENCE_LOW
    if card.opinion_section_found and strong_bank:
        return CONFIDENCE_HIGH
    if card.opinion_section_found or strong_bank:
        return CONFIDENCE_MEDIUM
    return CONFIDENCE_MEDIUM if not located.used_fallback else CONFIDENCE_LOW


def score_document(raw: str, advisor_code: str = "",
                   config: Optional[Config] = None,
                   content_hint: str = "") -> ScoreCard:
    """Score a raw filing (HTML or text) end to end."""
    cfg = config or Config()
    doc: Document = normalise(raw, content_hint=content_hint)
    return score_normalised(doc, advisor_code=advisor_code, config=cfg)


def score_normalised(doc: Document, advisor_code: str = "",
                     config: Optional[Config] = None) -> ScoreCard:
    cfg = config or Config()
    bank, how = detect_bank(doc.text, advisor_code=advisor_code)
    located = locate(doc, bank=bank)

    fees = detectors.detect_fees(
        located.fee_passages, bank=bank,
        percentage_counts_as_amount=cfg.percentage_counts_as_amount)
    ties = detectors.detect_ties(
        located.ties_passages, bank=bank,
        count_unquantified_past_fees=cfg.count_unquantified_past_fees)

    # Enrich every evidence quote with its location in the filing:
    # page number (real or estimated) and enclosing section title.
    def _section_of(par_idx: int) -> str:
        for sec in located.sections:
            if sec.start_par <= par_idx < sec.end_par:
                return sec.title
        return ""

    for item in (fees, ties):
        for e in item.evidence:
            e.page = doc.page_label(e.paragraph_index)
            e.section = _section_of(e.paragraph_index)

    card = ScoreCard(
        fees=fees, ties=ties,
        bank_key=bank.key, bank_name=bank.canonical, bank_resolution=how,
        opinion_section_found=located.opinion_section_found,
        used_fallback=located.used_fallback,
        sections=[{"title": s.title, "kind": s.kind,
                   "paragraphs": [s.start_par, s.end_par]} for s in located.sections],
    )

    # Flags for the reviewer.
    if fees.score == 0 and ties.score == 0:
        card.flags.append("NO_COI_DISCLOSURE_FOUND")
    elif fees.score == 0:
        card.flags.append("NO_FEE_DISCLOSURE_FOUND")
    elif ties.score == 0:
        card.flags.append("NO_TIES_DISCLOSURE_FOUND")
    if not located.opinion_section_found:
        card.flags.append("OPINION_SECTION_NOT_FOUND")
    if card.bank_resolution == "generic":
        card.flags.append("ADVISOR_NOT_RECOGNISED")
    if card.bank_resolution == "text-multi":
        card.flags.append("MULTIPLE_PROFILED_BANKS_IN_TEXT")
    if any("negative assurance" in n for n in ties.notes):
        card.flags.append("NEGATIVE_ASSURANCE_TIES")
    if any("percentage of transaction value" in n for n in fees.notes):
        card.flags.append("FEE_AMOUNT_AS_PERCENTAGE")

    card.confidence = _grade_confidence(card, located)
    if "NEGATIVE_ASSURANCE_TIES" in card.flags and card.confidence == CONFIDENCE_HIGH:
        card.confidence = CONFIDENCE_MEDIUM
    return card
