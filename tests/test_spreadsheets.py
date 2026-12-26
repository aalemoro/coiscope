"""Deal lists as people really save them."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from coiscope.excel_io import InputError, read_deals  # noqa: E402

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
