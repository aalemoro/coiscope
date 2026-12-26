"""COIScope — analysis of conflict-of-interest disclosures in M&A fairness opinions.

COIScope locates the fairness-opinion sections of SEC merger filings
(DEFM14A, SC 14D-9, S-4, PREM14A), extracts the conflict-of-interest (COI)
passages, and scores them on the two-item scale used in fairness-opinion
disclosure research:

* ``COI_Contingent_Fees`` (0-3): dollar amount, fee structure, and
  determinability of the advisory-to-opinion fee ratio.
* ``COI_Material_Ties``   (0-3): detailed prior relationships, past fees
  paid, and future relationship arrangements.

Every score is backed by verbatim evidence quotes and a confidence grade so
that results remain fully auditable for research use.
"""

__version__ = "1.1.0"

# Version of the scoring rule set. Bump whenever detector patterns change so
# that runs remain comparable and reproducible across analyses.
RULESET_VERSION = "2026.12-1"

from .scoring import score_document, ScoreCard  # noqa: E402,F401
from .pipeline import Pipeline, DealInput, DealResult  # noqa: E402,F401
