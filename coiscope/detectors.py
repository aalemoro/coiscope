"""Sub-item detectors for the two COI disclosure items.

The scoring scheme follows the research coding instructions used for
fairness-opinion COI disclosure quality (SEC Regulation M-A, Item 1015(b)(4),
and FINRA Rule 5150):

``COI_Contingent_Fees`` — three sub-items:
    AMOUNT     the dollar amount of the bank's compensation is disclosed;
    STRUCTURE  the structure of the fee is described (contingency, timing,
               components, crediting, rate basis);
    RATIO      the disclosure allows the reader to determine the ratio of
               advisory fees to opinion fees.

``COI_Material_Ties`` — three sub-items:
    PRIOR_DETAIL  prior relationships are described in a detailed way
                  (specific engagements, instruments or counterparties, not
                  just "services from time to time");
    PAST_FEES     fees paid/owed for past services are disclosed;
    FUTURE        future or contemplated relationships are disclosed.

Item score = number of sub-items present (floor of 1 whenever the filing
contains at least a general description of that COI dimension; 0 when the
dimension is not addressed at all).

Every detector returns the sub-item flag together with the sentence-level
evidence and the identifier of the pattern that fired, so that each score in
the output can be traced back to verbatim filing language.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .textutils import split_sentences, snippet
from .banks import BankProfile


MONEY = r"\$\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:million|billion|thousand))?"
PCT = r"\d+(?:\.\d+)?\s?%"

_FLAGS = re.IGNORECASE


def _rx(pattern: str) -> re.Pattern:
    return re.compile(pattern, _FLAGS)


@dataclass
class Evidence:
    sub_item: str
    pattern_id: str
    sentence: str
    paragraph_index: int
    page: str = ""       # "p. 28" (real) or "~p. 28" (estimated), "" unknown
    section: str = ""    # title of the section the paragraph belongs to

    @property
    def location(self) -> str:
        parts = [p for p in (self.section, self.page) if p]
        return ", ".join(parts)

    def to_dict(self) -> dict:
        return {
            "sub_item": self.sub_item,
            "pattern": self.pattern_id,
            "quote": self.sentence,
            "paragraph": self.paragraph_index,
            "page": self.page,
            "section": self.section,
        }


@dataclass
class ItemResult:
    item: str                       # "fees" | "ties"
    general_found: bool = False
    sub_items: Dict[str, bool] = field(default_factory=dict)
    evidence: List[Evidence] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    @property
    def score(self) -> int:
        n = sum(1 for v in self.sub_items.values() if v)
        if n == 0:
            return 1 if self.general_found else 0
        return min(3, max(1, n))

    def to_dict(self) -> dict:
        return {
            "item": self.item,
            "score": self.score,
            "general_found": self.general_found,
            "sub_items": self.sub_items,
            "evidence": [e.to_dict() for e in self.evidence],
            "notes": self.notes,
        }


# ===========================================================================
# Shared sentence classifiers
# ===========================================================================

# Sentences that are about indemnification or expense reimbursement only —
# excluded from every detector.
_EXCLUDE_ONLY = _rx(
    r"^(?:[^.]{0,60})?(?:the company|it)?\s*(?:has (?:also )?agreed to|will|shall)\s*"
    r"(?:reimburse|indemnify)"
)
_PER_SHARE = _rx(r"per\s+share")

# Payments that are not advisory compensation: regulatory fines,
# disgorgement, litigation amounts, taxes. A settlement fine "agreed to pay
# a fine of $100,000" must never count as the bank's fee.
_FEE_NOISE = _rx(
    r"\bfine[sd]?\b|penalt(?:y|ies)|disgorgement|restitution|prejudgment"
    r"|civil (?:money )?penalt|litigation|lawsuit|class action"
    r"|taxes?\b|filing fee|termination fee|break-?up fee|severance")

# --- fee context ------------------------------------------------------------

FEE_CONTEXT = _rx(
    r"(?:fee|fees|compensation|compensated|remuneration)\b"
    r"|agreed to pay|will pay|has paid|shall pay|is (?:to be )?paid"
    r"|entitled to (?:receive|a fee)|became entitled"
)
FEE_SERVICE_LINK = _rx(
    r"in connection with|for (?:its|his|their|our) (?:services|engagement|opinion)"
    r"|as (?:its |the )?(?:exclusive )?financial advisor|for (?:rendering|delivering|providing)"
    r"|upon (?:delivery|rendering)|engagement letter|for acting as|advisory"
    r"|opinion|transaction fee|success fee|retainer"
)

# General fee disclosure (floor-1 trigger): the filing says the bank gets
# paid for this engagement, without necessarily giving amount/structure.
GENERAL_FEE = [
    ("fee.general.pay", _rx(r"(?:agreed|agrees) to pay [^.]{0,120}?(?:fee|compensation)")),
    ("fee.general.receive", _rx(r"(?:will|shall|to) receive [^.]{0,80}?(?:fee|compensation)")),
    ("fee.general.entitled", _rx(r"entitled to (?:receive )?[^.]{0,60}?fee")),
    ("fee.general.customary", _rx(r"customary fee")),
    ("fee.general.paid_for_services", _rx(r"(?:fee|compensation) [^.]{0,80}?for (?:its|the) services")),
    ("fee.general.engagement_letter", _rx(r"engagement letter [^.]{0,120}?(?:fee|compensation|entitled)")),
]

# AMOUNT --------------------------------------------------------------------

AMOUNT_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("fee.amount.fee_of", _rx(
        rf"(?:fee|fees|compensation|payment)s?\b[^.]{{0,140}}?{MONEY}")),
    ("fee.amount.money_fee", _rx(
        rf"{MONEY}[^.]{{0,80}}?\b(?:fee|fees|compensation)")),
    ("fee.amount.pay_money", _rx(
        rf"(?:pay|paid|payable to|receive[d]?)\b[^.]{{0,100}}?{MONEY}")),
    ("fee.amount.hourly", _rx(
        rf"(?:rate|rates)\b[^.]{{0,60}}?{MONEY}\s?(?:to\s?{MONEY}\s?)?(?:an|per)\s+hour")),
]
PCT_AMOUNT = ("fee.amount.pct_of_value", _rx(
    rf"{PCT}\s+of\s+the\s+(?:transaction|aggregate|total|merger|offer|equity|enterprise)[^.]{{0,60}}?(?:value|consideration|price)?"))

# STRUCTURE -------------------------------------------------------------------

STRUCTURE_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("fee.structure.contingent", _rx(
        r"(?:is |are |was |were |be |being |fee )?contingent (?:up)?on")),
    ("fee.structure.payable_upon", _rx(
        r"(?:payable|becomes? payable|became payable|due|earned)\s+"
        r"(?:up)?on\b|payable at (?:the )?(?:closing|completion|consummation)")),
    ("fee.structure.opinion_delivery", _rx(
        r"upon (?:the )?(?:delivery|rendering) of (?:its|the|such|an?) (?:opinion|fairness opinion)")),
    ("fee.structure.whether_or_not", _rx(
        r"whether or not (?:the |any )?(?:opinion|transaction|merger|offer|conclusion)")),
    ("fee.structure.creditable", _rx(
        r"credit(?:able|ed)? against|offset against|net of the")),
    ("fee.structure.components", _rx(
        r"(?:engagement|retainer|announcement|opinion|success|completion|transaction|advisory|monthly|quarterly) fee")),
    ("fee.structure.rate_basis", _rx(
        rf"at a rate|(?:per|an) hour|hourly|monthly retainer|{PCT}\s+of")),
    ("fee.structure.portion", _rx(
        r"(?:a |the |significant |substantial |principal |no )?portion of "
        r"(?:which|the fees?|such fees?|its fees?)")),
    ("fee.structure.not_contingent", _rx(
        r"(?:no portion|none) of (?:which|the fee|such fee)[^.]{0,60}?contingent"
        r"|(?:fee |opinion )?(?:is|was) not contingent")),
]

# Fee components used for the RATIO determination ---------------------------

_OPINION_FEE_CTX = _rx(
    r"opinion fee|fee [^.]{0,80}?(?:for|upon) (?:the )?(?:delivery|rendering) of"
    r"|(?:delivery|rendering) of (?:its|the|such) opinion|fairness opinion fee"
    r"|fee [^.]{0,40}?for delivering its opinion|upon rendering (?:its|the) opinion")
_COMPLETION_FEE_CTX = _rx(
    r"contingent (?:up)?on [^.]{0,60}?(?:completion|consummation|closing|success)"
    r"|payable [^.]{0,40}?(?:up)?on [^.]{0,50}?(?:completion|consummation|closing)"
    r"|transaction fee|success fee|completion fee|advisory fee|aggregate fee")
_ENGAGEMENT_FEE_CTX = _rx(r"engagement fee|retainer")
_HOURLY_FEE_CTX = _rx(rf"(?:rate|rates)[^.]{{0,60}}?(?:an|per) hour|hourly")
_OF_WHICH_SPLIT = _rx(
    rf"{MONEY}[^.]{{0,120}}?of which[^.]{{0,80}}?{MONEY}"
    rf"|of which[^.]{{0,40}}?{MONEY}[^.]{{0,80}}?(?:payable|became payable|paid)")


def _has_money(sentence: str) -> bool:
    return re.search(MONEY, sentence) is not None


# --- ties context ------------------------------------------------------------

GENERAL_TIES = [
    ("ties.general.provided_services", _rx(
        r"(?:has|have|had|having) (?:in the past |previously |from time to time )?"
        r"provided [^.]{0,120}?services")),
    ("ties.general.performed_services", _rx(
        r"(?:performed|rendered|provides?|providing) [^.]{0,80}?"
        r"(?:investment banking|financial advisory|commercial banking|banking|advisory|underwriting|financing|consulting) services")),
    ("ties.general.relationship", _rx(
        r"(?:maintain|maintains|maintained|have|has|had) [^.]{0,80}?"
        r"(?:banking|business|commercial|lending|advisory|investment banking)[^.]{0,40}? relationships?")),
    ("ties.general.material_rel", _rx(r"material relationships?")),
    # "Ordinary course" counts only in a securities/banking context —
    # the ubiquitous "litigation arising in the ordinary course of business"
    # boilerplate is about the company, not the advisor.
    ("ties.general.ordinary_course", _rx(
        r"in the ordinary course of [^.]{0,60}?business[^.]{0,160}?"
        r"(?:trade|trading|securities|positions?|market maker|broker"
        r"|banking|financial|investment)"
        r"|in the ordinary course of [^.]{0,40}?"
        r"(?:trading|brokerage|securities|banking) (?:business|activities)")),
    ("ties.general.trading", _rx(
        r"(?:actively )?trades?\b[^.]{0,100}?securities|may [^.]{0,40}?trade\b"
        r"|hold (?:a )?long or short position|market maker")),
]

# Vague engagement references that do NOT qualify as detailed prior ties.
_VAGUE_ENGAGEMENT = _rx(
    r"consideration of [^.]{0,60}?(?:acquisitions|transactions|alternatives)"
    r"|business acquisitions and other strategic transactions"
    r"|(?:various|certain|general) [^.]{0,40}?services (?:to|for) (?:us|the company)[^.]{0,20}?$"
    r"|from time to time(?:\s|,|\.)?$")

# Firm-qualification boilerplate ("nationally recognized investment banking
# firm … continually engaged in the valuation of businesses…") describes the
# bank's credentials, not a relationship with the deal parties, and must not
# trigger the ties item.
_QUALIFICATION_BLURB = _rx(
    r"(?:continually|frequently|regularly) engaged in"
    r"|(?:nationally|internationally) recognized"
    r"|as (?:a )?part of its investment banking (?:business|activities)"
    r"|substantial experience in transactions similar"
    r"|reputation as (?:a|an) [^.]{0,60}?(?:investment banking|advisory) firm"
    r"|specializ(?:es|ing) in")

_ROLE = (r"(?:joint[- ])?(?:lead[- ])?(?:book(?:-| )?runn(?:er|ing)( manager)?|underwriter|"
         r"co[- ]?manager|placement agent|initial purchaser|dealer[- ]manager|"
         r"arranger|syndication agent|administrative agent|documentation agent|"
         r"financial advis[oe]r|advisor|agent|manager|lender)")
_INSTRUMENT = (r"(?:public offering|offering|initial public offering|ipo|notes?|debentures?|"
               r"bonds?|credit (?:facility|facilities|agreement)|revolving|term loan|"
               r"loan|financing|facility|securitization|private placement|"
               r"follow-on|equity offering|debt offering|recapitalization|"
               r"restructuring|divestiture|spin-?off|tender offer)")

PRIOR_DETAIL_PATTERNS: List[Tuple[str, re.Pattern]] = [
    # acted/served as <role> in connection with <instrument or named deal>
    ("ties.prior.role_engagement", _rx(
        rf"(?:acted|acting|served|serving|engaged) as (?:an? |the )?{_ROLE}"
        rf"[^.]{{0,160}}?(?:in connection with|with respect to|for|under)[^.]{{0,120}}?"
        rf"(?:{_INSTRUMENT}|acquisition of [A-Z][\w&., -]+|sale of [A-Z][\w&., -]+|merger with [A-Z][\w&., -]+)")),
    # lender / party under a credit agreement
    ("ties.prior.lender", _rx(
        rf"(?:is|are|was|were|acts? as) (?:a |the )?(?:lender|agent|arranger|participant)"
        rf"[^.]{{0,80}}?(?:under|in)[^.]{{0,60}}?(?:credit|loan|facility|indenture)")),
    # provided <specific service> in connection with <instrument / named deal>
    ("ties.prior.service_engagement", _rx(
        rf"provided [^.]{{0,80}}?(?:underwriting|financing|advisory|investment banking|commercial banking)"
        rf"[^.]{{0,60}}?services[^.]{{0,80}}?in connection with[^.]{{0,120}}?"
        rf"(?:{_INSTRUMENT}|acquisition of [A-Z][\w&., -]+)")),
    # named past engagement: "in connection with the acquisition of <Name>"
    ("ties.prior.named_deal", _rx(
        r"in connection with (?:the |its |their )?"
        r"(?:acquisition|sale|purchase|divestiture|merger|combination|disposition) of "
        r"[A-Z][\w&.,' -]{2,60}")),
    # equity stakes / co-investments
    ("ties.prior.equity", _rx(
        r"(?:owns?|hold[s]?|held|co-?invest(?:ed|s)?)[^.]{0,60}?"
        r"(?:equity interest|shares|securities|limited partnership interest)[^.]{0,40}?"
        r"(?:in|of) (?:the company|parent|[A-Z])")),
    # currently engaged on other matters
    ("ties.prior.current_other", _rx(
        r"(?:currently|presently) (?:engaged|acting|providing|serving)[^.]{0,100}?"
        r"(?:unrelated|other|separate)")),
]

PAST_FEES_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("ties.pastfees.received_amount", _rx(
        rf"(?:received|earned|realized|recognized|paid)[^.]{{0,80}}?"
        rf"(?:fees|compensation)[^.]{{0,60}}?{MONEY}"
        rf"|(?:fees|compensation) of (?:approximately )?{MONEY}[^.]{{0,100}}?"
        rf"(?:past|prior|previous|during|in connection with)")),
    ("ties.pastfees.aggregate", _rx(
        rf"aggregate [^.]{{0,40}}?(?:fees|compensation)[^.]{{0,60}}?{MONEY}")),
    ("ties.pastfees.outstanding", _rx(
        rf"outstanding balance of (?:approximately )?{MONEY}[^.]{{0,120}}?fees"
        rf"|unpaid fees")),
    ("ties.pastfees.received_unquantified", _rx(
        r"(?:received|receives|has received|have received|earned)[^.]{0,60}?"
        r"(?:customary )?(?:fees|compensation)[^.]{0,80}?"
        r"(?:for|in connection with)[^.]{0,60}?(?:such|these|those|past|prior|its|their|the foregoing)?[^.]{0,30}?services"
        r"|for which (?:it|they|we)[^.]{0,40}?(?:received|receives?|have received|has received)[^.]{0,40}?"
        r"(?:customary )?(?:fees|compensation)")),
]
_PAST_FEES_QUANTIFIED_IDS = {"ties.pastfees.received_amount",
                             "ties.pastfees.aggregate",
                             "ties.pastfees.outstanding"}

FUTURE_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("ties.future.may_provide", _rx(
        r"may (?:in the future )?(?:provide|seek to provide|perform|render|be engaged)"
        r"[^.]{0,80}?(?:services|advice)")),
    ("ties.future.in_future", _rx(
        r"in the future[^.]{0,80}?(?:provide|receive|perform|engage|services|compensation|relationship)")),
    ("ties.future.expect_fees", _rx(
        r"(?:expects?|would expect|anticipates?) to receive[^.]{0,60}?(?:fees|compensation)")),
    ("ties.future.contemplated", _rx(
        r"mutually understood to be contemplated|is contemplated|are contemplated")),
    ("ties.future.will_arrange", _rx(
        r"will (?:provide|arrange|participate in|act as)[^.]{0,80}?"
        r"(?:financing|services|facility|underwriting)")),
    ("ties.future.obligation_paid", _rx(
        r"(?:obligation|balance|amount)[^.]{0,60}?will be paid[^.]{0,80}?"
        r"(?:prior to|upon|at)[^.]{0,60}?(?:completion|consummation|closing)")),
]

NEGATIVE_TIES = _rx(
    r"no (?:other )?material relationships? (?:has |have )?existed"
    r"|(?:there (?:has|have|is|are|were) been )?no material relationships?"
    r"|not (?:had|have) any material relationship"
    r"|no [^.]{0,40}?relationship[^.]{0,60}?(?:during|in) the (?:past|prior|last) two years")


# ===========================================================================
# Detection
# ===========================================================================

def _scan(sentences: List[Tuple[int, str]],
          patterns: List[Tuple[str, re.Pattern]],
          sub_item: str,
          require: Optional[re.Pattern] = None,
          forbid: Optional[List[re.Pattern]] = None) -> List[Evidence]:
    out: List[Evidence] = []
    for par_idx, sent in sentences:
        if forbid and any(f.search(sent) for f in forbid):
            continue
        if require and not require.search(sent):
            continue
        for pid, rx in patterns:
            if rx.search(sent):
                out.append(Evidence(sub_item=sub_item, pattern_id=pid,
                                    sentence=snippet(sent), paragraph_index=par_idx))
                break
    return out


def _sentences_of(passages: List[Tuple[int, str]]) -> List[Tuple[int, str]]:
    sentences: List[Tuple[int, str]] = []
    for par_idx, text in passages:
        for s in split_sentences(text):
            sentences.append((par_idx, s))
    return sentences


def detect_fees(passages: List[Tuple[int, str]],
                bank: Optional[BankProfile] = None,
                percentage_counts_as_amount: bool = True) -> ItemResult:
    """Score COI_Contingent_Fees sub-items over candidate passages.

    ``passages`` is a list of ``(paragraph_index, paragraph_text)`` believed
    to relate to the engagement/fee disclosure.
    """
    res = ItemResult(item="fees")
    sentences = _sentences_of(passages)

    # Keep only sentences in a fee context that concern the engagement,
    # excluding pure indemnification/reimbursement and per-share consideration.
    fee_sents = []
    for par_idx, s in sentences:
        if _EXCLUDE_ONLY.search(s) or _FEE_NOISE.search(s):
            continue
        if FEE_CONTEXT.search(s) and FEE_SERVICE_LINK.search(s):
            fee_sents.append((par_idx, s))

    if not fee_sents:
        return res

    # General description (floor 1).
    gen = _scan(fee_sents, GENERAL_FEE, "fees.general")
    if gen:
        res.general_found = True
        res.evidence.append(gen[0])

    # AMOUNT
    amount_pats = list(AMOUNT_PATTERNS)
    if percentage_counts_as_amount:
        amount_pats.append(PCT_AMOUNT)
    amt = _scan(fee_sents, amount_pats, "AMOUNT", forbid=[_PER_SHARE])
    if amt:
        res.sub_items["AMOUNT"] = True
        res.evidence.extend(amt[:2])
        if all(e.pattern_id == "fee.amount.pct_of_value" for e in amt):
            res.notes.append("Amount disclosed as percentage of transaction value only.")
    else:
        res.sub_items["AMOUNT"] = False

    # STRUCTURE
    struct = _scan(fee_sents, STRUCTURE_PATTERNS, "STRUCTURE")
    res.sub_items["STRUCTURE"] = bool(struct)
    res.evidence.extend(struct[:2])

    # RATIO — determinable advisory-to-opinion split.
    ratio_evidence: Optional[Evidence] = None
    components = set()
    for par_idx, s in fee_sents:
        has_amt = _has_money(s) or (percentage_counts_as_amount and re.search(PCT, s))
        if _OF_WHICH_SPLIT.search(s):
            ratio_evidence = Evidence("RATIO", "fee.ratio.of_which",
                                      snippet(s), par_idx)
        if _OPINION_FEE_CTX.search(s) and has_amt:
            components.add("opinion")
            ratio_evidence = ratio_evidence or Evidence(
                "RATIO", "fee.ratio.components", snippet(s), par_idx)
        if _COMPLETION_FEE_CTX.search(s) and has_amt:
            components.add("completion")
        if _ENGAGEMENT_FEE_CTX.search(s) and has_amt:
            components.add("engagement")
        if _HOURLY_FEE_CTX.search(s) and has_amt:
            components.add("hourly")
    determinable = (
        ratio_evidence is not None and ratio_evidence.pattern_id == "fee.ratio.of_which"
    ) or ("opinion" in components and len(components) >= 2)
    res.sub_items["RATIO"] = bool(determinable)
    if determinable and ratio_evidence:
        res.evidence.append(ratio_evidence)

    # Ensure floor when sub-items found but general trigger missed.
    if any(res.sub_items.values()):
        res.general_found = True

    if bank and bank.key != "GENERIC":
        hits = bank.signature_hits(" ".join(s for _, s in fee_sents))
        if hits:
            res.notes.append(f"Matched {bank.canonical} house language: “{hits[0][:90]}…”")
    return res


def detect_ties(passages: List[Tuple[int, str]],
                bank: Optional[BankProfile] = None,
                count_unquantified_past_fees: bool = True) -> ItemResult:
    """Score COI_Material_Ties sub-items over candidate passages."""
    res = ItemResult(item="ties")
    sentences = _sentences_of(passages)
    if not sentences:
        return res

    usable = [(i, s) for i, s in sentences
              if not _EXCLUDE_ONLY.search(s) and not _QUALIFICATION_BLURB.search(s)]

    # Negative assurance ("no material relationship existed…").
    for par_idx, s in usable:
        if NEGATIVE_TIES.search(s):
            res.general_found = True
            res.notes.append("Explicit negative assurance (no material relationship) — "
                             "review recommended: coding scheme does not define this case.")
            res.evidence.append(Evidence("ties.negative", "ties.negative",
                                         snippet(s), par_idx))
            break

    gen = _scan(usable, GENERAL_TIES, "ties.general")
    if gen:
        res.general_found = True
        res.evidence.append(gen[0])

    # PRIOR_DETAIL — specific past engagements; vague references excluded.
    prior = _scan(usable, PRIOR_DETAIL_PATTERNS, "PRIOR_DETAIL",
                  forbid=[_VAGUE_ENGAGEMENT])
    res.sub_items["PRIOR_DETAIL"] = bool(prior)
    res.evidence.extend(prior[:2])

    # PAST_FEES
    past = _scan(usable, PAST_FEES_PATTERNS, "PAST_FEES")
    if past and not count_unquantified_past_fees:
        past = [e for e in past if e.pattern_id in _PAST_FEES_QUANTIFIED_IDS]
    res.sub_items["PAST_FEES"] = bool(past)
    if past:
        res.evidence.extend(past[:2])
        if all(e.pattern_id == "ties.pastfees.received_unquantified" for e in past):
            res.notes.append("Past fees disclosed without amounts "
                             "(counted per default configuration).")

    # FUTURE — future services/fees/arrangements; ordinary-course trading
    # boilerplate alone does not qualify.
    fut = _scan(usable, FUTURE_PATTERNS, "FUTURE")
    res.sub_items["FUTURE"] = bool(fut)
    res.evidence.extend(fut[:2])

    if any(res.sub_items.values()):
        res.general_found = True

    if bank and bank.key != "GENERIC":
        hits = bank.signature_hits(" ".join(s for _, s in usable))
        if hits:
            res.notes.append(f"Matched {bank.canonical} house language: “{hits[0][:90]}…”")
    return res
