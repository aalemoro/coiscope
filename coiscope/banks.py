"""Per-bank disclosure profiles.

Investment banks reuse language across fairness opinions: each firm has a
house template for the fee paragraph and the material-relationships
("ordinary course") paragraph that survives from deal to deal with only the
names and numbers changed. COIScope exploits this by carrying, for every
frequent fairness-opinion provider, a profile with:

* ``aliases`` — spellings under which the bank appears in filings and in
  deal databases (SDC/Refinitiv-style short codes included);
* ``signatures`` — house boilerplate fragments, used to (a) confirm which
  bank wrote the opinion, (b) anchor the COI passages inside long filings,
  and (c) raise confidence when a known template is recognised;
* ``fee_anchors`` / ``ties_anchors`` — bank-specific sentence openers for
  the two COI paragraphs.

Deals from banks without a profile fall back to the ``GENERIC`` profile,
which relies on the shared pattern library in :mod:`coiscope.detectors`.

All fragments are matched case-insensitively with flexible whitespace, and
bank name placeholders written as ``{B}`` are replaced by the bank's alias
pattern at compile time.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Pattern, Sequence


@dataclass
class BankProfile:
    key: str
    canonical: str
    aliases: Sequence[str]
    # Short codes used by deal databases / the sample spreadsheet.
    codes: Sequence[str] = ()
    # House boilerplate; substrings with {B} placeholder for the bank name.
    signatures: Sequence[str] = ()
    fee_anchors: Sequence[str] = ()
    ties_anchors: Sequence[str] = ()
    notes: str = ""

    _alias_re: Optional[Pattern] = field(default=None, repr=False, compare=False)
    _signature_res: Optional[List[Pattern]] = field(default=None, repr=False, compare=False)

    # --- compiled helpers -------------------------------------------------

    def alias_pattern(self) -> str:
        parts = []
        for alias in sorted({self.canonical, *self.aliases}, key=len, reverse=True):
            pat = re.escape(alias)
            # Allow flexible spacing/punctuation inside escaped aliases.
            pat = pat.replace(r"\ ", r"\s+").replace(r"\.", r"\.?\s*")
            # Word boundaries so short aliases ("Citi", "GS") cannot match
            # inside unrelated words ("citizens", "citing", …).
            pat = r"\b" + pat
            if alias and alias[-1].isalnum():
                pat += r"\b"
            parts.append(pat)
        return "(?:" + "|".join(parts) + ")"

    def alias_regex(self) -> Pattern:
        if self._alias_re is None:
            self._alias_re = re.compile(self.alias_pattern(), re.IGNORECASE)
        return self._alias_re

    def signature_regexes(self) -> List[Pattern]:
        if self._signature_res is None:
            compiled = []
            for frag in list(self.signatures) + list(self.fee_anchors) + list(self.ties_anchors):
                pat = re.escape(frag)
                pat = pat.replace(r"\{B\}", self.alias_pattern())
                pat = pat.replace(r"\ ", r"\s+")
                pat = pat.replace(r"\.\.\.", r"[^.]{0,120}?")
                compiled.append(re.compile(pat, re.IGNORECASE))
            self._signature_res = compiled
        return self._signature_res

    def signature_hits(self, text: str) -> List[str]:
        hits = []
        for rx in self.signature_regexes():
            m = rx.search(text)
            if m:
                hits.append(m.group(0)[:160])
        return hits


def _bank(key: str, canonical: str, aliases: Sequence[str], codes: Sequence[str] = (),
          signatures: Sequence[str] = (), fee_anchors: Sequence[str] = (),
          ties_anchors: Sequence[str] = (), notes: str = "") -> BankProfile:
    return BankProfile(key=key, canonical=canonical, aliases=aliases, codes=codes,
                       signatures=signatures, fee_anchors=fee_anchors,
                       ties_anchors=ties_anchors, notes=notes)


PROFILES: Dict[str, BankProfile] = {}


def _register(profile: BankProfile) -> None:
    PROFILES[profile.key] = profile


# ---------------------------------------------------------------------------
# Bulge bracket
# ---------------------------------------------------------------------------

_register(_bank(
    "JPM", "J.P. Morgan",
    aliases=["J.P. Morgan", "JPMorgan", "JP Morgan", "JPMorgan Chase",
             "J.P. Morgan Securities", "J.P. Morgan Securities Inc.",
             "J.P. Morgan Securities LLC", "JPMorgan Securities"],
    codes=["JPM", "JP-MORGAN", "JPMORGAN"],
    signatures=[
        "In the ordinary course of their businesses, {B} and its affiliates may actively trade",
        "{B} and its affiliates maintain banking and other business relationships",
        "{B} and its affiliates have had commercial or investment banking relationships",
        "as a part of its investment banking business, {B} and its affiliates are continually engaged in the valuation of businesses",
    ],
    fee_anchors=[
        "For services rendered in connection with the ... has agreed to pay {B}",
        "has agreed to pay {B} ... fee",
        "of which ... became payable ... delivery of ... opinion",
    ],
    ties_anchors=[
        "{B} and its affiliates have had ... relationships with",
        "for which it receives customary fees",
        "received fees ... aggregate",
    ],
    notes="Post-2010 letters typically split the fee: 'of which $X became payable "
          "upon delivery of the opinion', which makes the advisory-to-opinion "
          "ratio directly determinable. Older letters (2000-2005) more often use "
          "an engagement fee credited against a percentage transaction fee.",
))

_register(_bank(
    "GS", "Goldman Sachs",
    aliases=["Goldman Sachs", "Goldman, Sachs & Co.", "Goldman Sachs & Co.",
             "Goldman Sachs & Co. LLC", "Goldman"],
    codes=["GS", "GOLDMAN-SACHS", "GOLDMAN"],
    signatures=[
        "{B} and its affiliates are engaged in advisory, underwriting and financing, principal investing, sales and trading, research, investment management",
        "{B} and its affiliates and employees, and funds or other entities they manage",
        "may at any time purchase, sell, hold or vote long or short positions",
        "{B} also has provided certain ... services to",
        "{B} has provided certain investment banking services to",
        "may have committed and may commit in the future to invest in private equity funds",
    ],
    fee_anchors=[
        "has agreed to pay {B} a transaction fee of",
        "all of which is payable upon consummation",
        "the principal portion of which is payable upon consummation",
    ],
    ties_anchors=[
        "{B} has provided certain investment banking services ... from time to time",
        "during the two year period ended ... has recognized compensation for financial advisory and/or underwriting services",
        "may also in the future provide investment banking services",
    ],
    notes="Modern Goldman COI paragraphs enumerate concrete past engagements "
          "(bookrunner on specific notes offerings etc.) and often quantify "
          "compensation recognised from the counterparty over the past two years.",
))

_register(_bank(
    "MS", "Morgan Stanley",
    aliases=["Morgan Stanley", "Morgan Stanley & Co.", "Morgan Stanley & Co. Incorporated",
             "Morgan Stanley & Co. LLC"],
    codes=["MORGAN-STANLEY", "MS"],
    signatures=[
        "In the two years prior to the date hereof, {B} has provided",
        "{B} may also seek to provide financial advisory and financing services",
        "and would expect to receive fees for the rendering of these services",
        "{B}, its affiliates, directors and officers may at any time invest on a principal basis",
    ],
    fee_anchors=[
        "has agreed to pay {B} a fee",
        "portions of which are payable",
    ],
    ties_anchors=[
        "In the two years prior to the date hereof, {B} has provided financial advisory and financing services",
        "and has received fees in connection with such services",
    ],
    notes="The 'two years prior to the date hereof' opener is a stable Morgan "
          "Stanley anchor for the material-ties paragraph across the sample period.",
))

_register(_bank(
    "MERRILL", "Merrill Lynch",
    aliases=["Merrill Lynch", "Merrill Lynch & Co.",
             "Merrill Lynch, Pierce, Fenner & Smith", "Merrill"],
    codes=["MERRILL", "ML"],
    signatures=[
        "{B} ... have, in the past, provided financial services to",
        "may continue to do so and have received, and may receive, fees for the rendering of such services",
        "in the ordinary course of ... business, {B} ... may actively trade",
    ],
    fee_anchors=["has agreed to pay {B} ... fee"],
    ties_anchors=["have, in the past, provided financial services"],
))

_register(_bank(
    "BOA_MERRILL", "BofA Merrill Lynch",
    aliases=["BofA Merrill Lynch", "Banc of America Securities", "Bank of America",
             "BofA Securities", "Merrill Lynch, Pierce, Fenner & Smith Incorporated"],
    codes=["BOA-MERRILL", "BOA", "BANCAMERICA", "BA-SEC-LLC", "BOFA"],
    signatures=[
        "{B} and its affiliates comprise a full service securities firm and commercial bank",
        "in the ordinary course of ... businesses, ... may invest or hold long or short positions",
        "have provided, currently are providing, and in the future may provide, investment banking, commercial banking and other financial services",
        "and have received or in the future may receive compensation for the rendering of these services",
    ],
    fee_anchors=["the Company has agreed to pay {B} ... fee", "a portion of which was payable upon"],
    ties_anchors=["have provided, currently are providing, and in the future may provide"],
    notes="The 'have provided, currently are providing, and in the future may "
          "provide' triplet virtually guarantees the future-relationships "
          "sub-item is disclosed in BofA opinions.",
))

_register(_bank(
    "CITI", "Citigroup",
    aliases=["Citigroup", "Citigroup Global Markets", "Citigroup Global Markets Inc.",
             "Salomon Smith Barney", "Citi"],
    codes=["CITIGROUP", "SSB", "CITI"],
    signatures=[
        "{B} and its affiliates in the past have provided, and currently provide, services to",
        "unrelated to the proposed ... for which services {B} and such affiliates have received and expect to receive compensation",
        "in the ordinary course of ... business, {B} and its affiliates may actively trade or hold the securities",
    ],
    fee_anchors=["for its services ... payable ... upon", "an aggregate fee of"],
    ties_anchors=["in the past have provided, and currently provide, services to"],
))

_register(_bank(
    "CS", "Credit Suisse",
    aliases=["Credit Suisse", "Credit Suisse First Boston", "CSFB",
             "Credit Suisse Securities (USA)", "CS First Boston"],
    codes=["CS-GROUP", "CS-FB-CS", "CSFB"],
    signatures=[
        "{B} and its affiliates may have provided other financial advice and services, and may in the future provide such advice and services",
        "for which ... have received, and would expect to receive, compensation",
        "{B} is a full service securities firm engaged in securities trading and brokerage activities",
    ],
    fee_anchors=["a significant portion of which is contingent upon", "customary fee"],
    ties_anchors=["may have provided other financial advice and services"],
))

_register(_bank(
    "UBS", "UBS",
    aliases=["UBS", "UBS Securities", "UBS Securities LLC", "UBS Investment Bank",
             "UBS Warburg"],
    codes=["UBS-INV-BANK", "UBS"],
    signatures=[
        "in the past, {B} and its affiliates have provided investment banking services to",
        "unrelated to the proposed ... for which {B} and its affiliates received compensation",
        "in the ordinary course of business, {B} and its affiliates may hold or trade",
    ],
    fee_anchors=["a portion of which is payable in connection with the delivery of its opinion"],
    ties_anchors=["have provided investment banking services ... unrelated to the proposed"],
    notes="UBS fee sentences habitually flag the opinion-fee portion, which "
          "supports the ratio sub-item.",
))

_register(_bank(
    "DB", "Deutsche Bank",
    aliases=["Deutsche Bank", "Deutsche Bank Securities", "Deutsche Bank Securities Inc.",
             "Deutsche Bank Alex. Brown"],
    codes=["DEUTSCHE-BANK", "DB"],
    signatures=[
        "{B} is an internationally recognized investment banking firm",
        "one or more members of the {B} Group have, from time to time, provided",
        "may provide, investment banking, commercial banking (including extension of credit) and other financial services",
        "for which it has received, and in the future may receive, compensation",
    ],
    fee_anchors=["a portion of which became payable upon delivery", "fee for its services as financial advisor"],
    ties_anchors=["have, from time to time, provided ... services"],
))

_register(_bank(
    "LEH", "Lehman Brothers",
    aliases=["Lehman Brothers", "Lehman Brothers Inc.", "Lehman"],
    codes=["LEH", "LEHMAN"],
    signatures=[
        "As compensation for its services in connection with the ... has agreed to pay {B}",
        "in the ordinary course of its business, {B} may actively trade in the securities",
        "{B} has performed various investment banking services for",
        "and has received customary fees for such services",
    ],
    fee_anchors=["As compensation for its services in connection with"],
    ties_anchors=["has performed various investment banking services"],
))

_register(_bank(
    "WACHOVIA", "Wachovia Securities",
    aliases=["Wachovia Securities", "Wachovia Capital Markets", "Wachovia",
             "First Union Securities"],
    codes=["WACHOVIA-SEC", "WACHOVIA"],
    signatures=[
        "{B} is a trade name of Wachovia Capital Markets",
        "have provided ... financing ... and other services ... for which we received customary fees",
        "maintain ... lending relationships",
    ],
    fee_anchors=["agreed to pay {B}"],
    ties_anchors=["lending relationships", "received customary fees"],
))


# ---------------------------------------------------------------------------
# Advisory / mid-market houses
# ---------------------------------------------------------------------------

_register(_bank(
    "HL", "Houlihan Lokey",
    aliases=["Houlihan Lokey", "Houlihan Lokey Howard & Zukin",
             "Houlihan Lokey Capital", "Houlihan Lokey Financial Advisors"],
    codes=["HOULIHAN-LOKEY", "HLHZ"],
    signatures=[
        "{B} and certain of its affiliates have in the past provided investment banking, financial advisory and/or other financial or consulting services to",
        "may provide such services ... in the future, for which ... have received, and may receive, compensation",
        "{B} and certain of its affiliates and certain of ... respective employees may commit to invest in private equity or other investment funds",
        "no portion of ... fee is contingent upon the successful completion",
    ],
    fee_anchors=[
        "{B} became entitled to a fee of",
        "for its services, {B} is entitled to receive a fee",
        "no portion of which is contingent upon",
        "became payable upon the delivery of ... opinion",
    ],
    ties_anchors=[
        "have in the past provided investment banking, financial advisory and/or other financial or consulting services",
    ],
    notes="Houlihan Lokey ships a long standardized COI block; the "
          "'no portion of the fee is contingent' sentence is a house marker "
          "(fee structure disclosed) and the past/future services block covers "
          "prior and future relationships in one paragraph.",
))

_register(_bank(
    "LAZARD", "Lazard",
    aliases=["Lazard", "Lazard Freres & Co.", "Lazard Frères & Co.", "Lazard Freres",
             "Lazard Middle Market"],
    codes=["LAZARD"],
    signatures=[
        "In the ordinary course of their respective businesses, {B} and its affiliates ... may actively trade securities",
        "{B} in the past has provided ... investment banking services to",
        "for which it has received ... compensation",
    ],
    fee_anchors=["has agreed to pay {B} a fee", "payable upon the closing"],
    ties_anchors=["in the past has provided ... investment banking services"],
))

_register(_bank(
    "EVERCORE", "Evercore",
    aliases=["Evercore", "Evercore Partners", "Evercore Group L.L.C."],
    codes=["EVERCORE-PTNRS", "EVERCORE"],
    signatures=[
        "During the two year period prior to the date hereof, no material relationship existed between Evercore",
        "we may provide financial or other services to ... in the future and in connection with any such services we may receive compensation",
        "in the ordinary course of business, Evercore or its affiliates may actively trade",
    ],
    fee_anchors=["fee of ... payable upon (?:rendering|delivery)", "opinion fee"],
    ties_anchors=["no material relationship existed", "may provide financial or other services"],
    notes="Evercore frequently includes an explicit negative statement "
          "('no material relationship existed during the past two years'), "
          "which the scorer flags separately rather than treating as a "
          "detailed prior-relationship disclosure.",
))

_register(_bank(
    "MOELIS", "Moelis & Company",
    aliases=["Moelis & Company", "Moelis", "Moelis & Company LLC"],
    codes=["MOELIS-CO", "MOELIS"],
    signatures=[
        "{B} and its affiliates in the past have provided and currently may be providing investment banking and other services to",
        "and in the future may provide such services",
        "have received or may receive compensation for such services",
    ],
    fee_anchors=["a portion of which is payable upon delivery of its opinion"],
    ties_anchors=["in the past have provided and currently may be providing"],
))

_register(_bank(
    "DUFF", "Duff & Phelps",
    aliases=["Duff & Phelps", "Duff and Phelps", "Duff & Phelps, LLC",
             "Duff & Phelps Securities"],
    codes=["DUFF-PHELPS"],
    signatures=[
        "{B} has been engaged ... to serve as an independent financial advisor",
        "no portion of ... fee is contingent upon the consummation",
        "{B} has not had a material relationship with",
    ],
    fee_anchors=["no portion of ... fee is contingent"],
    ties_anchors=["has not had a material relationship"],
))

_register(_bank(
    "STIFEL", "Stifel, Nicolaus",
    aliases=["Stifel, Nicolaus & Company", "Stifel Nicolaus", "Stifel",
             "Stifel Nicolaus Weisel", "Thomas Weisel Partners", "SNW"],
    codes=["STIFEL", "SNW", "THOMAS-WEISEL"],
    signatures=[
        "in the ordinary course of its business, {B} actively trades the equity securities",
        "may at any time hold a long or short position in ... securities",
        "{B} also acted as underwriter in connection with",
    ],
    fee_anchors=["has agreed to pay {B} a fee of", "which is contingent on the completion"],
    ties_anchors=["actively trades the equity securities", "acted as underwriter in connection with"],
))


# ---------------------------------------------------------------------------
# Sector specialists (FIG, healthcare, tech) & regional brokers
# ---------------------------------------------------------------------------

_register(_bank(
    "SANDLER", "Sandler O'Neill",
    aliases=["Sandler O'Neill", "Sandler O'Neill & Partners", "Sandler ONeill",
             "Sandler O'Neill + Partners, L.P."],
    codes=["SANDLER-ONEILL", "SANDLER"],
    signatures=[
        "{B}'s fee is contingent upon",
        "In the ordinary course of ... business as a broker-dealer, {B} may purchase securities from and sell securities to",
        "{B} has not provided any other investment banking services to",
        "may effect transactions in the securities of",
    ],
    fee_anchors=["fee is contingent upon", "at the time the merger is completed"],
    ties_anchors=["business as a broker-dealer"],
    notes="Ubiquitous in bank-holding-company mergers; fee paragraphs are short "
          "and usually express the fee as a percentage of aggregate merger "
          "consideration with a completion contingency.",
))

_register(_bank(
    "KBW", "Keefe, Bruyette & Woods",
    aliases=["Keefe, Bruyette & Woods", "Keefe Bruyette & Woods", "KBW",
             "Keefe, Bruyette & Woods, Inc."],
    codes=["KEEFE", "KBW"],
    signatures=[
        "{B} is a nationally recognized investment banking firm with substantial experience in transactions similar to the merger",
        "as specialists in the securities of banking companies",
        "in the ordinary course of ... business as a broker-dealer, ... may ... purchase securities from and sell securities to",
    ],
    fee_anchors=["at the time of closing ... a cash fee", "contingent upon the consummation"],
    ties_anchors=["as specialists in the securities of banking companies"],
))

_register(_bank(
    "PIPER", "Piper Jaffray",
    aliases=["Piper Jaffray", "U.S. Bancorp Piper Jaffray", "Piper Sandler",
             "Piper Jaffray & Co."],
    codes=["PIPER-JAFFRAY", "PIPER"],
    signatures=[
        "in the ordinary course of ... business, {B} and its affiliates may actively trade securities",
        "{B} ... in the past provided ... financing and investment banking services",
    ],
    fee_anchors=["a substantial portion of which is contingent upon"],
    ties_anchors=["in the past provided ... services"],
))

_register(_bank(
    "JEFFERIES", "Jefferies",
    aliases=["Jefferies", "Jefferies & Company", "Jefferies LLC",
             "Jefferies Broadview"],
    codes=["JEFFERIES"],
    signatures=[
        "{B} has been engaged by the Company to act as financial advisor",
        "we have provided or may provide, from time to time in the future, certain ... services",
        "in the ordinary course of our business, we and our affiliates may trade or hold securities",
    ],
    fee_anchors=["a portion of which was payable upon delivery of ... opinion"],
    ties_anchors=["may provide, from time to time in the future"],
))

_register(_bank(
    "RAYMOND", "Raymond James",
    aliases=["Raymond James", "Raymond James & Associates", "Raymond James Financial"],
    codes=["RAYMOND", "RAYMOND-JAMES"],
    signatures=[
        "{B} has been engaged in the investment banking business",
        "in the ordinary course of ... business, {B} may trade in the securities",
        "{B} has provided certain investment banking services ... in the past",
    ],
    fee_anchors=["upon delivery of its opinion", "contingent upon the closing"],
    ties_anchors=["has provided certain investment banking services"],
))

_register(_bank(
    "RBC", "RBC Capital Markets",
    aliases=["RBC Capital Markets", "RBC", "RBC Capital Markets, LLC",
             "RBC Dain Rauscher"],
    codes=["RBC-CAP-MKTS", "RBC"],
    signatures=[
        "{B}, as part of its investment banking services, is regularly engaged in the valuation of businesses and their securities",
        "in the ordinary course of business, {B} may act as a market maker",
    ],
    fee_anchors=["a portion of which is payable upon rendering ... opinion"],
    ties_anchors=["may act as a market maker"],
))

_register(_bank(
    "BAIRD", "Robert W. Baird",
    aliases=["Robert W. Baird & Co.", "Robert W. Baird", "Baird"],
    codes=["BAIRD"],
    signatures=[
        "{B} is a full service securities firm",
        "in the ordinary course of ... business, ... may from time to time trade the securities",
    ],
    fee_anchors=["payable upon delivery of ... opinion", "contingent upon consummation"],
    ties_anchors=["may from time to time trade the securities"],
))

_register(_bank(
    "STEPHENS", "Stephens Inc.",
    aliases=["Stephens Inc.", "Stephens", "Stephens, Inc."],
    codes=["STEPHENS"],
    signatures=[
        "{B} is a nationally recognized investment banking firm",
        "in the ordinary course of ... business, {B} and its affiliates may trade",
    ],
    fee_anchors=["customary fee", "contingent upon the closing"],
    ties_anchors=["may trade ... for ... own account"],
))

_register(_bank(
    "WBLAIR", "William Blair",
    aliases=["William Blair & Company", "William Blair"],
    codes=["WILLIAM-BLAIR", "WBLAIR"],
    signatures=[
        "{B} has been engaged in the investment banking business since",
        "we continually undertake the valuation of investment securities",
    ],
    fee_anchors=["a fee of ... became payable ... upon delivery"],
    ties_anchors=["has provided investment banking services"],
))

_register(_bank(
    "COWEN", "Cowen",
    aliases=["Cowen and Company", "Cowen & Co.", "SG Cowen", "Cowen"],
    codes=["COWEN", "SG-COWEN"],
    signatures=[
        "{B} ... as part of its investment banking business, is continually engaged in the valuation of businesses",
        "in the ordinary course of its business, {B} ... trades the equity securities",
    ],
    fee_anchors=["became payable upon delivery of ... opinion"],
    ties_anchors=["trades the equity securities"],
))

_register(_bank(
    "OPPENHEIMER", "Oppenheimer",
    aliases=["Oppenheimer & Co.", "Oppenheimer", "CIBC Oppenheimer",
             "CIBC World Markets"],
    codes=["OPPENHEIMER", "CIBC"],
    signatures=[
        "in the ordinary course of business, {B} and its affiliates may actively trade",
    ],
    fee_anchors=["became payable ... upon ... delivery of its opinion"],
    ties_anchors=["may actively trade"],
))

_register(_bank(
    "NEEDHAM", "Needham & Company",
    aliases=["Needham & Company", "Needham"],
    codes=["NEEDHAM"],
    signatures=[
        "{B} is a nationally recognized investment banking firm",
        "in the normal course of its business, {B} may actively trade the equity securities",
    ],
    fee_anchors=["is not contingent upon", "contingent upon the consummation"],
    ties_anchors=["may actively trade the equity securities"],
))

_register(_bank(
    "ROBERTSON", "Robertson Stephens",
    aliases=["Robertson Stephens", "FleetBoston Robertson Stephens",
             "BancBoston Robertson Stephens"],
    codes=["ROBERTSON-STEPHENS"],
    signatures=[
        "{B} is an internationally recognized investment banking firm",
        "as part of its investment banking business, {B} is frequently engaged in the valuation of businesses",
        "in the ordinary course of business, {B} may actively trade the securities",
    ],
    fee_anchors=["entitled to receive a fee for delivering its opinion",
                 "contingent upon consummation of the merger"],
    ties_anchors=["has provided financial advisory services ... from time to time"],
))

_register(_bank(
    "DRESNER", "Dresner",
    aliases=["Dresner Investment Services", "Dresner Partners", "Dresner"],
    codes=["DRESNER"],
    signatures=["{B}, as part of its investment banking activities, is regularly engaged in the valuation of businesses"],
    fee_anchors=["fees at a rate ranging from", "due ... upon rendering its opinion"],
    ties_anchors=["having provided certain financial advisory services"],
))

_register(_bank(
    "BEAR", "Bear Stearns",
    aliases=["Bear, Stearns & Co.", "Bear Stearns", "Bear Stearns & Co."],
    codes=["BEAR", "BEAR-STEARNS"],
    signatures=[
        "{B} has been previously engaged by the Company to provide certain investment banking",
        "in the ordinary course of business, {B} may actively trade the equity securities",
        "for which services {B} has received customary fees",
    ],
    fee_anchors=["a substantial portion of which is contingent", "payable upon consummation"],
    ties_anchors=["has been previously engaged ... to provide"],
))

_register(_bank(
    "BARCLAYS", "Barclays Capital",
    aliases=["Barclays Capital", "Barclays", "Barclays Capital Inc."],
    codes=["BARCLAYS-CAP", "BARCLAYS"],
    signatures=[
        "{B} is acting as financial advisor to",
        "have performed various investment banking and financial services for",
        "expect to perform such services in the future, and have received, and expect to receive, customary fees",
    ],
    fee_anchors=["a portion of which became payable upon the delivery"],
    ties_anchors=["have performed various investment banking and financial services"],
))

_register(_bank(
    "BLACKSTONE", "The Blackstone Group",
    aliases=["The Blackstone Group", "Blackstone Group", "Blackstone Advisory Partners",
             "Blackstone"],
    codes=["BLACKSTONE", "BLACKSTONE-ADV"],
    signatures=[
        "{B} and its affiliates in the past have provided financial advisory services",
        "may provide such services in the future",
    ],
    fee_anchors=["payable upon delivery of ... opinion", "fee ... upon consummation"],
    ties_anchors=["in the past have provided financial advisory services"],
))

_register(_bank(
    "ALLEN", "Allen & Company",
    aliases=["Allen & Company", "Allen & Company LLC", "Allen & Co."],
    codes=["ALLEN", "ALLEN-CO"],
    signatures=[
        "{B} has acted as financial advisor to",
        "in the ordinary course of business, {B} and its affiliates may trade",
    ],
    fee_anchors=["fee ... payable upon"],
    ties_anchors=["from time to time performed investment banking"],
))

_register(_bank(
    "GREENHILL", "Greenhill & Co.",
    aliases=["Greenhill & Co.", "Greenhill", "Greenhill & Co., LLC"],
    codes=["GREENHILL"],
    signatures=[
        "{B} has acted as financial advisor to the Board of Directors",
        "we have not provided any financial advisory ... services to",
    ],
    fee_anchors=["a fee ... became payable upon delivery of this opinion"],
    ties_anchors=["have not provided any financial advisory"],
))

_register(_bank(
    "PERELLA", "Perella Weinberg Partners",
    aliases=["Perella Weinberg Partners", "Perella Weinberg", "Tudor, Pickering, Holt"],
    codes=["PERELLA-WEINBERG", "PERELLA"],
    signatures=[
        "{B} and its affiliates may in the future provide investment banking and other financial services",
        "no material relationship ... during the prior two years",
    ],
    fee_anchors=["a portion of which was payable upon the rendering of its opinion"],
    ties_anchors=["may in the future provide investment banking"],
))

_register(_bank(
    "CENTERVIEW", "Centerview Partners",
    aliases=["Centerview Partners", "Centerview Partners LLC", "Centerview"],
    codes=["CENTERVIEW"],
    signatures=[
        "members of {B}'s deal team",
        "{B} has not been engaged to provide financial advisory or other services to",
        "we received customary compensation",
    ],
    fee_anchors=["payable upon the rendering of ... opinion"],
    ties_anchors=["has not been engaged to provide financial advisory"],
))

_register(_bank(
    "HHARRIS", "Howard Frazier Barker Elliott / other boutiques",
    aliases=["Howard Frazier Barker Elliott", "Hempstead & Co.", "Capitalink",
             "vFinance Investments"],
    codes=[],
    signatures=[],
    notes="Catch-all example of small valuation boutiques; handled by GENERIC "
          "patterns in practice.",
))


GENERIC = _bank(
    "GENERIC", "Unrecognised advisor",
    aliases=["the financial advisor"],
    signatures=[],
    notes="Fallback profile: relies solely on the shared COI pattern library.",
)


# ---------------------------------------------------------------------------
# Resolution helpers
# ---------------------------------------------------------------------------

def _norm_code(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (code or "").upper())


_CODE_INDEX: Dict[str, str] = {}
for _p in PROFILES.values():
    for _c in list(_p.codes) + [_p.key]:
        _CODE_INDEX[_norm_code(_c)] = _p.key


def resolve_by_code(code: str) -> Optional[BankProfile]:
    """Resolve a deal-database advisor code (e.g. ``HOULIHAN-LOKEY``).

    Cells occasionally carry several advisors separated by newlines,
    semicolons or slashes; the first resolvable one wins.
    """
    if not code:
        return None
    tokens = [t for t in re.split(r"[\n;/|]+", str(code)) if t.strip()]
    if len(tokens) > 1:
        for token in tokens:
            profile = resolve_by_code(token)
            if profile is not None:
                return profile
        return None
    n = _norm_code(code)
    if not n:
        return None
    if n in _CODE_INDEX:
        return PROFILES[_CODE_INDEX[n]]
    # Prefix / containment fallback: "CS-FB-CS" -> CS, "UBS-INV-BANK" -> UBS.
    for key, target in _CODE_INDEX.items():
        if key and len(key) >= 3 and (n.startswith(key) or key.startswith(n) or key in n):
            return PROFILES[target]
    return None


def resolve_in_text(text: str) -> List[BankProfile]:
    """All profiled banks whose aliases appear in the document text."""
    found = []
    for p in PROFILES.values():
        if p.alias_regex().search(text):
            found.append(p)
    return found


def detect_bank(text: str, advisor_code: str = "") -> tuple[BankProfile, str]:
    """Pick the best profile for a filing.

    Returns ``(profile, how)`` where ``how`` describes the resolution path
    ("code+text", "code", "text", "generic") for the audit trail.
    """
    by_code = resolve_by_code(advisor_code)
    if by_code is not None:
        if by_code.alias_regex().search(text):
            return by_code, "code+text"
        return by_code, "code"
    in_text = resolve_in_text(text)
    if len(in_text) == 1:
        return in_text[0], "text"
    if in_text:
        # Several profiled banks appear (e.g. the acquirer's advisor is
        # mentioned too). The fairness-opinion writer is named far more
        # often, so rank by alias frequency; house-signature hits break ties.
        def rank(p: BankProfile):
            mentions = len(p.alias_regex().findall(text))
            return (mentions, len(p.signature_hits(text)))
        ranked = sorted(in_text, key=rank, reverse=True)
        best, runner_up = ranked[0], ranked[1]
        # Only call it ambiguous when the top two are genuinely close.
        how = "text" if rank(best)[0] >= 3 * max(1, rank(runner_up)[0]) else "text-multi"
        return best, how
    return GENERIC, "generic"
