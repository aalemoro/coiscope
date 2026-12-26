"""Deal lists as people really save them, and the workbook that comes back."""

import os
import sys
import tempfile
import unittest

import openpyxl

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from coiscope.config import Config  # noqa: E402
from coiscope.excel_io import InputError, read_deals, write_results  # noqa: E402
from coiscope.pipeline import BUNDLED_SCHEME, DealInput, Pipeline  # noqa: E402

LINK_A = "https://www.sec.gov/Archives/edgar/data/1105360/000119312510204018/dsc14d9.htm"
LINK_B = "https://www.sec.gov/Archives/edgar/data/1002119/000101287001502522/ddefm14a.txt"


class CsvDealListTests(unittest.TestCase):
    def read(self, text: str):
        return read_deals(text.encode("utf-8"), filename="deals.csv")

    def test_a_list_of_links_and_nothing_else(self):
        # One column: the only repeated punctuation is that of the links.
        deals = self.read(f"seclink\n{LINK_A}\n{LINK_B}\n")
        self.assertEqual([(d.row, d.url) for d in deals],
                         [(2, LINK_A), (3, LINK_B)])

    def test_a_single_link_with_windows_line_ends(self):
        deals = self.read(f"seclink\r\n{LINK_A}\r\n")
        self.assertEqual([d.url for d in deals], [LINK_A])

    def test_semicolons_and_tabs_are_separators(self):
        for sep in (";", "\t", "|"):
            deals = self.read(f"seclink{sep}target_name\n"
                              f"{LINK_A}{sep}Salary.com, Inc.\n")
            self.assertEqual([(d.url, d.target_name) for d in deals],
                             [(LINK_A, "Salary.com, Inc.")], repr(sep))

    def test_a_quoted_comma_stays_inside_its_cell(self):
        deals = self.read('target_name,seclink,target_FO_advisor\n'
                          f'"Salary.com, Inc.",{LINK_A},STIFEL\n')
        self.assertEqual((deals[0].target_name, deals[0].url, deals[0].advisor_code),
                         ("Salary.com, Inc.", LINK_A, "STIFEL"))

    def test_a_byte_order_mark_does_not_hide_the_header(self):
        deals = read_deals(b"\xef\xbb\xbfseclink,target_name\n"
                           + LINK_A.encode() + b",Salary.com\n",
                           filename="deals.csv")
        self.assertEqual(deals[0].url, LINK_A)

    def test_no_link_column_is_said_in_words(self):
        with self.assertRaises(InputError) as caught:
            self.read("target_name,acquirer_name\nAlpha,Beta\n")
        self.assertIn("link column", str(caught.exception))

    def test_the_sample_deal_list_of_the_repository(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        deals = read_deals(os.path.join(root, "examples", "sample_deals.csv"))
        self.assertEqual(len(deals), 5)
        self.assertEqual([d.advisor_code for d in deals],
                         ["STIFEL", "ROBERTSON-STEPHENS", "DRESNER", "JPM",
                          "HOULIHAN-LOKEY"])
        self.assertTrue(all(d.url.startswith("https://www.sec.gov/Archives/")
                            for d in deals))
        self.assertEqual(deals[0].date_announced, "2010-08-31")


class WorkbookTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        pipeline = Pipeline(Config(cache_dir=os.path.join(self.dir.name, "cache")))
        deals = [
            DealInput(row=2, url=BUNDLED_SCHEME + "salary_com_2010.txt",
                      target_name="Salary.com", advisor_code="STIFEL"),
            # A press release with no opinion in it: scored 0/0, low confidence.
            DealInput(row=3, url=BUNDLED_SCHEME + "guilford_2004_prelim.txt",
                      target_name="Guilford Mills"),
            DealInput(row=4, url="", target_name="No link"),
        ]
        results = pipeline.run(deals, workers=1)
        path = os.path.join(self.dir.name, "out.xlsx")
        write_results(path, results, pipeline.run_manifest())
        self.sheet = openpyxl.load_workbook(path)["Scores"]
        self.headers = [c.value for c in self.sheet[1]]

    def coloured(self, row: int):
        """Titles of the cells of a row that carry a fill, with the colour."""
        found = {}
        for title, cell in zip(self.headers, self.sheet[row]):
            if cell.fill is not None and cell.fill.fill_type == "solid":
                found[title] = cell.fill.fgColor.rgb[-6:]
        return found

    def value(self, row: int, title: str):
        return self.sheet.cell(row=row, column=self.headers.index(title) + 1).value

    def test_the_confidence_cell_is_the_one_coloured(self):
        self.assertEqual(self.value(2, "Confidence"), "high")
        self.assertEqual(self.coloured(2), {"Confidence": "DCFCE7"})
        self.assertEqual(self.value(3, "Confidence"), "low")
        self.assertEqual(self.coloured(3), {"Confidence": "FEE2E2"})

    def test_a_deal_without_a_result_has_no_colour(self):
        self.assertEqual(self.value(4, "Status"), "skipped")
        self.assertEqual(self.coloured(4), {})

    def test_sub_items_are_written_beside_their_item(self):
        self.assertEqual([self.value(2, t) for t in (
            "COI_Contingent_Fees", "Fees: amount", "Fees: structure",
            "Fees: ratio determinable", "COI_Material_Ties",
            "Ties: prior detail", "Ties: past fees", "Ties: future",
            "COI_score (0-1)")],
            [3, "yes", "yes", "yes", 3, "yes", "yes", "yes", 1])
        self.assertEqual(self.value(3, "COI_Contingent_Fees"), 0)
        self.assertIn("NO_COI_DISCLOSURE_FOUND", self.value(3, "Flags"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
