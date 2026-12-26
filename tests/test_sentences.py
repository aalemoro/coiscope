"""Sentence boundaries, and what they do to the scores.

The detectors work one sentence at a time, so a sentence cut in the wrong
place loses its evidence: "has agreed to pay J.P." carries no amount and
"Morgan a fee of $10 million" no longer says who pays whom.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from coiscope.scoring import score_document  # noqa: E402
from coiscope.textutils import split_sentences  # noqa: E402


FEE = ("In connection with the merger, the Company has agreed to pay {bank} "
       "a fee of $10 million, a substantial portion of which is contingent "
       "upon consummation of the merger.")
TIES = ("{bank} and its affiliates have in the past provided investment "
        "banking services to the Company, for which they received customary "
        "fees.")


def filing(bank: str) -> str:
    return "\n\n".join([
        "OPINION OF THE COMPANY'S FINANCIAL ADVISOR",
        f"The Company retained {bank} as its financial advisor in connection "
        "with the merger.",
        FEE.format(bank=bank),
        TIES.format(bank=bank),
        "THE MERGER AGREEMENT",
        "The following is a summary of the merger agreement.",
    ])


class InitialsTests(unittest.TestCase):
    def test_initials_do_not_end_a_sentence(self):
        for bank in ("J.P. Morgan", "Robert W. Baird & Co. Incorporated",
                     "A.G. Edwards & Sons, Inc.", "W.R. Hambrecht + Co.",
                     "C.E. Unterberg, Towbin"):
            sentence = FEE.format(bank=bank)
            self.assertEqual(split_sentences(sentence), [sentence], bank)

    def test_two_sentences_after_a_name_with_initials(self):
        text = ("A.G. Edwards has in the past provided services to the "
                "Company. It received customary fees.")
        self.assertEqual(split_sentences(text), [
            "A.G. Edwards has in the past provided services to the Company.",
            "It received customary fees."])

    def test_a_lettered_annex_still_ends_its_sentence(self):
        for label in ("Annex B", "Exhibit A", "Schedule C", "Class A"):
            text = (f"The full text is set out in {label}. The Company has "
                    "agreed to pay a fee.")
            self.assertEqual(len(split_sentences(text)), 2, label)

    def test_ordinary_boundaries_are_unchanged(self):
        self.assertEqual(
            split_sentences("The fee is $2.5 million. The Company also "
                            "agreed to reimburse expenses."),
            ["The fee is $2.5 million.",
             "The Company also agreed to reimburse expenses."])
        self.assertEqual(
            split_sentences("See Section 4. Morgan Stanley acted as advisor."),
            ["See Section 4.", "Morgan Stanley acted as advisor."])


class SpellingOfTheBankTests(unittest.TestCase):
    """The same disclosure must score the same however the bank is spelt."""

    def scores(self, bank: str, code: str):
        card = score_document(filing(bank), advisor_code=code)
        return (card.fees_score, card.fees.sub_items,
                card.ties_score, card.ties.sub_items)

    def test_jp_morgan_with_and_without_full_stops(self):
        plain = self.scores("JPMorgan", "JPM")
        self.assertEqual(plain[0], 2)       # amount and structure
        self.assertEqual(plain[2], 1)       # unquantified past fees
        self.assertEqual(self.scores("J.P. Morgan", "JPM"), plain)

    def test_baird_short_and_full_name(self):
        self.assertEqual(self.scores("Robert W. Baird & Co. Incorporated", "BAIRD"),
                         self.scores("Baird", "BAIRD"))

    def test_evidence_quotes_the_whole_sentence(self):
        card = score_document(filing("J.P. Morgan"), advisor_code="JPM")
        amount = [e for e in card.fees.evidence if e.sub_item == "AMOUNT"]
        self.assertEqual([e.sentence for e in amount],
                         [FEE.format(bank="J.P. Morgan")])
        general = [e for e in card.ties.evidence if e.sub_item == "ties.general"]
        self.assertTrue(general[0].sentence.startswith("J.P. Morgan and its"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
