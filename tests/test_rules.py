"""The coding rules one at a time, on sentences written for the purpose.

The packaged benchmark documents test the rules together; here each
sub-item, each exclusion and each option has a sentence of its own, so a
change to one pattern shows up as one failing line. The expectations follow
docs/METHODOLOGY.md.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from coiscope.config import Config  # noqa: E402
from coiscope.detectors import ItemResult, detect_fees, detect_ties  # noqa: E402
from coiscope.discovery import DiscoveryQuery, discover, parse_form_index  # noqa: E402
from coiscope.edgar import EdgarError  # noqa: E402
from coiscope.pipeline import BUNDLED_SCHEME, DealInput, Pipeline  # noqa: E402
from coiscope.scoring import score_document  # noqa: E402
from coiscope.validation import BENCHMARKS, REGRESSIONS, compare_to_gold  # noqa: E402


def fees(*sentences, **options):
    result = detect_fees(list(enumerate(sentences)), **options)
    return result.score, sorted(k for k, v in result.sub_items.items() if v)


def ties(*sentences, **options):
    result = detect_ties(list(enumerate(sentences)), **options)
    return result.score, sorted(k for k, v in result.sub_items.items() if v)


class ItemScoreTests(unittest.TestCase):
    def test_score_is_the_number_of_sub_items_with_a_floor_of_one(self):
        item = ItemResult(item="fees")
        self.assertEqual(item.score, 0)
        item.general_found = True
        self.assertEqual(item.score, 1)
        item.sub_items = {"AMOUNT": True, "STRUCTURE": False, "RATIO": False}
        self.assertEqual(item.score, 1)
        item.sub_items = {"AMOUNT": True, "STRUCTURE": True, "RATIO": False}
        self.assertEqual(item.score, 2)
        item.sub_items = {"AMOUNT": True, "STRUCTURE": True, "RATIO": True}
        self.assertEqual(item.score, 3)


class FeeRuleTests(unittest.TestCase):
    def test_a_fee_without_amount_or_structure_is_the_floor(self):
        self.assertEqual(fees(
            "The Company has agreed to pay Smith Barney a customary fee for "
            "its services in connection with the merger."), (1, []))

    def test_amount(self):
        self.assertEqual(fees(
            "The Company has agreed to pay Smith Barney a fee of $2,500,000 "
            "for its services in connection with the merger."), (1, ["AMOUNT"]))

    def test_structure(self):
        self.assertEqual(fees(
            "For its services as financial advisor, the Company has agreed to "
            "pay Smith Barney a fee, a substantial portion of which is "
            "contingent upon consummation of the merger."), (1, ["STRUCTURE"]))

    def test_an_of_which_split_makes_the_ratio_determinable(self):
        self.assertEqual(fees(
            "The Company has agreed to pay Smith Barney a fee of $2.5 million "
            "for its services, $500,000 of which became payable upon delivery "
            "of its opinion and the balance of which is contingent upon "
            "consummation of the merger."),
            (3, ["AMOUNT", "RATIO", "STRUCTURE"]))

    def test_two_priced_components_one_of_them_the_opinion_fee(self):
        self.assertEqual(fees(
            "The Company paid Smith Barney an opinion fee of $500,000 upon "
            "delivery of its opinion.",
            "A transaction fee of $2.0 million is payable upon consummation "
            "of the merger for its services as financial advisor."),
            (3, ["AMOUNT", "RATIO", "STRUCTURE"]))

    def test_one_priced_fee_alone_gives_no_ratio(self):
        # Amount and timing, but nothing to set the opinion fee against.
        self.assertEqual(fees(
            "The Company has agreed to pay Smith Barney a fee of $500,000 "
            "upon delivery of its opinion."), (2, ["AMOUNT", "STRUCTURE"]))

    def test_a_percentage_is_an_amount_only_under_the_default_option(self):
        sentence = ("For its services as financial advisor, Smith Barney will "
                    "receive a fee equal to 0.75% of the aggregate consideration.")
        self.assertEqual(fees(sentence), (2, ["AMOUNT", "STRUCTURE"]))
        self.assertEqual(fees(sentence, percentage_counts_as_amount=False),
                         (1, ["STRUCTURE"]))

    def test_reimbursement_and_indemnity_are_not_a_fee(self):
        self.assertEqual(fees(
            "The Company has agreed to reimburse Smith Barney for its "
            "expenses and to indemnify it against certain liabilities in "
            "connection with its engagement, including fees of counsel up to "
            "$50,000."), (0, []))

    def test_a_fine_is_not_a_fee(self):
        self.assertEqual(fees(
            "In connection with the settlement, the firm agreed to pay a "
            "fine of $100,000 as compensation."), (0, []))

    def test_a_sentence_about_something_else(self):
        self.assertEqual(fees("The merger agreement was signed on Tuesday."),
                         (0, []))


class TiesRuleTests(unittest.TestCase):
    def test_services_from_time_to_time_are_the_floor(self):
        self.assertEqual(ties(
            "Smith Barney has in the past provided investment banking "
            "services to the Company."), (1, []))

    def test_a_named_role_in_a_named_engagement_is_prior_detail(self):
        self.assertEqual(ties(
            "Smith Barney acted as lead underwriter in connection with the "
            "Company's initial public offering in 1999."), (1, ["PRIOR_DETAIL"]))

    def test_past_fees_with_and_without_an_amount(self):
        quantified = ("Smith Barney has in the past provided investment "
                      "banking services to the Company, for which it received "
                      "fees of approximately $1.2 million.")
        customary = ("Smith Barney has in the past provided services to the "
                     "Company, for which it received customary fees.")
        self.assertEqual(ties(quantified), (1, ["PAST_FEES"]))
        self.assertEqual(ties(quantified, count_unquantified_past_fees=False),
                         (1, ["PAST_FEES"]))
        self.assertEqual(ties(customary), (1, ["PAST_FEES"]))
        self.assertEqual(ties(customary, count_unquantified_past_fees=False),
                         (1, []))

    def test_future_services(self):
        self.assertEqual(ties(
            "Smith Barney may in the future provide investment banking "
            "services to the Company or Parent."), (1, ["FUTURE"]))

    def test_all_three(self):
        self.assertEqual(ties(
            "Smith Barney acted as lead underwriter in connection with the "
            "Company's initial public offering in 1999.",
            "It received fees of approximately $1.2 million in connection "
            "with such offering.",
            "Smith Barney may in the future provide financing services to "
            "Parent."), (3, ["FUTURE", "PAST_FEES", "PRIOR_DETAIL"]))

    def test_trading_boilerplate_is_general_and_never_future(self):
        self.assertEqual(ties(
            "In the ordinary course of business, Smith Barney may actively "
            "trade the securities of the Company for its own account and may "
            "at any time hold a long or short position in such securities."),
            (1, []))

    def test_the_bank_praising_itself_is_not_a_relationship(self):
        self.assertEqual(ties(
            "Smith Barney is a nationally recognized investment banking firm "
            "that is continually engaged in the valuation of businesses and "
            "has provided services to many companies."), (0, []))

    def test_litigation_in_the_ordinary_course_is_about_the_company(self):
        self.assertEqual(ties(
            "The Company is party to litigation arising in the ordinary "
            "course of business."), (0, []))

    def test_negative_assurance_is_the_floor_with_a_note(self):
        result = detect_ties([(0, "During the past two years, no material "
                                  "relationship has existed between Smith "
                                  "Barney and the Company.")])
        self.assertEqual(result.score, 1)
        self.assertTrue(any("negative assurance" in n for n in result.notes))


class WholeDocumentTests(unittest.TestCase):
    OPINION = "\n\n".join([
        "OPINION OF THE COMPANY'S FINANCIAL ADVISOR",
        "The Company retained JPMorgan as its financial advisor in "
        "connection with the merger.",
        "During the past two years, no material relationship has existed "
        "between JPMorgan and the Company.",
        "THE MERGER AGREEMENT",
        "The following is a summary of the merger agreement.",
    ])

    def test_negative_assurance_is_flagged_and_never_high_confidence(self):
        card = score_document(self.OPINION, advisor_code="JPM")
        self.assertEqual(card.ties_score, 1)
        self.assertIn("NEGATIVE_ASSURANCE_TIES", card.flags)
        # Section found and bank confirmed in the text would be "high".
        self.assertTrue(card.opinion_section_found)
        self.assertEqual(card.bank_resolution, "code+text")
        self.assertEqual(card.confidence, "medium")

    def test_composite_is_the_sum_over_six_and_empty_when_nothing_is_found(self):
        card = score_document(self.OPINION, advisor_code="JPM")
        self.assertEqual(card.coi_score,
                         round((card.fees_score + card.ties_score) / 6, 4))
        nothing = score_document("The annual meeting will be held in May.\n\n"
                                 "Directors will be elected.")
        self.assertEqual((nothing.fees_score, nothing.ties_score), (0, 0))
        self.assertIsNone(nothing.coi_score)
        self.assertEqual(nothing.confidence, "low")
        self.assertIn("NO_COI_DISCLOSURE_FOUND", nothing.flags)
        self.assertIn("ADVISOR_NOT_RECOGNISED", nothing.flags)

    def test_a_fund_is_flagged_and_a_reit_is_not(self):
        with tempfile.TemporaryDirectory() as cache:
            pipeline = Pipeline(Config(cache_dir=cache))

            def flags(target):
                result = pipeline.process_deal(DealInput(
                    row=2, url=BUNDLED_SCHEME + "salary_com_2010.txt",
                    target_name=target, advisor_code="STIFEL"))
                return result.card.flags

            self.assertEqual(flags("Nuveen Municipal Income Fund"),
                             ["FUND_OR_TRUST_TARGET"])
            self.assertEqual(flags("Great Lakes REIT"), [])
            self.assertEqual(flags("Salary.com Inc"), [])

    def test_the_packaged_cases_are_three_published_and_five_regressions(self):
        # The README and the methodology state these numbers.
        self.assertEqual(len(BENCHMARKS), 3)
        self.assertEqual(len(REGRESSIONS), 5)


INDEX = """Description:           Master Index of EDGAR Dissemination Feed by Form Type
Last Data Received:    March 31, 2005

Form Type   Company Name                                                  CIK         Date Filed  File Name
---------------------------------------------------------------------------------------------------------------------------------------------
DEFM14A     ALPHA  BANK CORP                                              1234        2005-01-14  edgar/data/1234/0001234567-05-000123.txt
DEFM14A     BETA INDUSTRIES INC                                           99          2005-02-01  edgar/data/99/0000000099-05-000007.txt
DEFM14A/A   GAMMA INC                                                     5           2005-02-02  edgar/data/5/0000000005-05-000001.txt
SC 14D9     DELTA BANKSHARES INC /DE/                                     777         2005-03-30  edgar/data/777/0000000777-05-000042.txt
SC 14D9/A   DELTA BANKSHARES INC /DE/                                     777         2005-03-31  edgar/data/777/0000000777-05-000043.txt
10-K        EPSILON CORP                                                  8           2005-03-01  edgar/data/8/0000000008-05-000001.txt
PREM14A     ZETA CO                                                       9           2005-03-02  edgar/data/9/0000000009-05-000002.txt
"""


class StandInClient:
    """Answers every quarter with the same index, except those listed."""

    def __init__(self, missing=()):
        self.missing = missing
        self.asked = []

    def _get(self, url):
        quarter = url.split("full-index/")[1].rsplit("/", 1)[0]
        self.asked.append(quarter)
        if quarter in self.missing:
            raise EdgarError("HTTP 404 fetching " + url)
        return INDEX, "text/plain"


class DiscoveryTests(unittest.TestCase):
    def test_amendments_and_other_forms_are_left_out(self):
        found = parse_form_index(INDEX, ("DEFM14A", "SC 14D9"))
        self.assertEqual(
            [(f.form_type, f.company, f.cik, f.date_filed, f.accession)
             for f in found],
            [("DEFM14A", "ALPHA BANK CORP", "1234", "2005-01-14",
              "0001234567-05-000123"),
             ("DEFM14A", "BETA INDUSTRIES INC", "99", "2005-02-01",
              "0000000099-05-000007"),
             ("SC 14D9", "DELTA BANKSHARES INC /DE/", "777", "2005-03-30",
              "0000000777-05-000042")])
        self.assertEqual(found[0].url, "https://www.sec.gov/Archives/edgar/"
                                       "data/1234/0001234567-05-000123.txt")

    def test_form_names_are_matched_whatever_their_case_and_spacing(self):
        self.assertEqual(len(parse_form_index(INDEX, ("defm14a",))), 2)
        self.assertEqual(len(parse_form_index(INDEX, ("SC14D9",))), 1)
        self.assertEqual(
            [f.company for f in parse_form_index(INDEX, ("PREM14A",))],
            ["ZETA CO"])

    def test_a_sweep_asks_for_every_quarter_and_survives_a_missing_one(self):
        client, said = StandInClient(missing=("2005/QTR2",)), []
        found = discover(DiscoveryQuery(2005, 2005), client=client,
                         progress=said.append)
        self.assertEqual(client.asked, ["2005/QTR1", "2005/QTR2",
                                        "2005/QTR3", "2005/QTR4"])
        self.assertEqual(len(found), 9)
        self.assertIn("index not available", said[1])
        self.assertTrue(said[3].endswith("total 9"))

    def test_company_filter_and_limit(self):
        client = StandInClient()
        found = discover(DiscoveryQuery(2005, 2006, company_contains="Bank",
                                        limit=3), client=client)
        self.assertEqual([f.company for f in found],
                         ["ALPHA BANK CORP", "DELTA BANKSHARES INC /DE/",
                          "ALPHA BANK CORP"])
        # It stops asking once the limit is reached.
        self.assertEqual(client.asked, ["2005/QTR1", "2005/QTR2"])


class AgreementTests(unittest.TestCase):
    def test_kappa_worked_by_hand(self):
        # Human, machine. Agreement 2 of 4. Chance agreement: the machine
        # says 3 twice, 1 and 0 once; the human says each of 0, 1, 2, 3 once:
        # (1/4)(2/4) + (1/4)(1/4) + (1/4)(1/4) + 0 = 0.25.
        # kappa = (0.50 - 0.25) / (1 - 0.25) = 1/3.
        report = compare_to_gold([(3, 3), (2, 1), (0, 0), (1, 3)],
                                 [(1, 1), (2, 2), (0, 1), (3, 3)])
        fees_report = report["COI_Contingent_Fees"]
        self.assertEqual(fees_report["n"], 4)
        self.assertEqual(fees_report["exact_agreement"], 0.5)
        self.assertEqual(fees_report["within_one"], 0.75)
        self.assertEqual(fees_report["cohens_kappa"], 0.3333)
        self.assertEqual(fees_report["confusion"],
                         {"0->0": 1, "1->3": 1, "2->1": 1, "3->3": 1})
        # Ties: 3 of 4 agree; chance (1/4)(2/4) + (1/4)(1/4) + (1/4)(1/4)
        # = 0.25; kappa = 0.5 / 0.75 = 2/3.
        self.assertEqual(report["COI_Material_Ties"]["cohens_kappa"], 0.6667)
        self.assertEqual(report["COI_Material_Ties"]["within_one"], 1.0)
        # The two items added up, deal by deal: 4|4, 4|3, 0|1, 4|6.
        self.assertEqual(report["combined_0_6"]["confusion"],
                         {"0->1": 1, "4->3": 1, "4->4": 1, "4->6": 1})


if __name__ == "__main__":
    unittest.main(verbosity=2)
