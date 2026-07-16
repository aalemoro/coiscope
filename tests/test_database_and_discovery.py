"""Tests for the persistence layer, discovery, page tracking and parallel runs."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from coiscope.config import Config  # noqa: E402
from coiscope.db import CoiDatabase, accession_from_url  # noqa: E402
from coiscope.discovery import parse_form_index, DiscoveryQuery  # noqa: E402
from coiscope.excel_io import export_database  # noqa: E402
from coiscope.pipeline import Pipeline, DealInput, BUNDLED_SCHEME  # noqa: E402
from coiscope.scoring import score_document  # noqa: E402
from coiscope.textutils import normalise  # noqa: E402

BENCH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "coiscope", "benchmarks")


def _tmp(name: str) -> str:
    return os.path.join(tempfile.gettempdir(), name)


class AccessionTests(unittest.TestCase):
    def test_accession_from_url_variants(self):
        self.assertEqual(
            accession_from_url("https://www.sec.gov/Archives/edgar/data/1/"
                               "000090951804000192/x.htm"),
            "0000909518-04-000192")
        self.assertEqual(
            accession_from_url("edgar/data/2/0001234567-05-000123.txt"),
            "0001234567-05-000123")
        self.assertEqual(accession_from_url("https://example.com/a.htm"), "")


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.path = _tmp("coiscope_db_test.db")
        if os.path.exists(self.path):
            os.remove(self.path)
        self.db = CoiDatabase(self.path)

    def tearDown(self):
        self.db.close()

    def test_dedup_and_enrichment(self):
        base = DealInput(row=2, url="https://www.sec.gov/Archives/edgar/data/9/"
                                    "0001111111-05-000111.txt")
        deal_id, created = self.db.upsert_deal(base, source="discovery")
        self.assertTrue(created)
        richer = DealInput(row=5, url=base.url, target_name="Rich Co",
                           advisor_code="JPM")
        same_id, created2 = self.db.upsert_deal(richer, source="spreadsheet")
        self.assertEqual(deal_id, same_id)
        self.assertFalse(created2)
        stored = self.db.deal_inputs()[0]
        self.assertEqual(stored.target_name, "Rich Co")     # enriched
        self.assertEqual(stored.advisor_code, "JPM")

    def test_pending_and_result_recording(self):
        deals = [DealInput(row=2, url=BUNDLED_SCHEME + "salary_com_2010.txt",
                           target_name="Salary.com", advisor_code="STIFEL"),
                 DealInput(row=3, url=BUNDLED_SCHEME + "guilford_2004_prelim.txt",
                           target_name="Guilford", advisor_code="GS")]
        self.db.upsert_many(deals, source="spreadsheet")
        pipe = Pipeline(Config(cache_dir=_tmp("coiscope_cache")), db=self.db)
        pipe.run(self.db.deal_inputs(only_pending=True), workers=2)
        self.assertEqual(len(self.db.deal_inputs(only_pending=True)), 0)
        stats = self.db.stats()
        self.assertEqual(stats["scored"], 2)
        rows = self.db.results()
        salary = next(r for r in rows if r["target_name"] == "Salary.com")
        self.assertEqual(salary["fees"], 3)
        self.assertIn("COI_Contingent_Fees = 3/3", salary["description"])

    def test_export_database(self):
        self.db.upsert_many(
            [DealInput(row=2, url=BUNDLED_SCHEME + "dianon_2002.txt",
                       target_name="Dianon", advisor_code="JPM")],
            source="spreadsheet")
        pipe = Pipeline(Config(cache_dir=_tmp("coiscope_cache")), db=self.db)
        pipe.run(self.db.deal_inputs(), workers=1)
        out = _tmp("coiscope_db_export.xlsx")
        export_database(out, self.db, pipe.run_manifest())
        import openpyxl
        wb = openpyxl.load_workbook(out)
        headers = [c.value for c in wb["Scores"][1]]
        self.assertIn("Description", headers)
        row = [c.value for c in wb["Scores"][2]]
        self.assertEqual(row[headers.index("COI_Contingent_Fees")], 2)
        self.assertIn("Fairness-opinion provider: J.P. Morgan",
                      row[headers.index("Description")])


class DiscoveryParserTests(unittest.TestCase):
    INDEX = """Description:           Form Index
Last Data Received:    2005-06-30

Form Type   Company Name    CIK    Date Filed    File Name
--------------------------------------------------------------------------
10-K        ALPHA CORP                        123456   2005-03-01   edgar/data/123456/0001234567-05-000001.txt
DEFM14A     TARGET ONE INC                    111111   2005-04-02   edgar/data/111111/0001234567-05-000123.txt
SC 14D9     TARGET TWO CO                     222222   2005-05-03   edgar/data/222222/0009876543-05-000456.txt
PREM14A     TARGET THREE LLC                  333333   2005-06-04   edgar/data/333333/0009876543-05-000789.txt
"""

    def test_parse_filters_forms(self):
        hits = parse_form_index(self.INDEX, ["DEFM14A", "SC 14D9"])
        self.assertEqual([h.company for h in hits],
                         ["TARGET ONE INC", "TARGET TWO CO"])
        self.assertTrue(hits[0].url.startswith(
            "https://www.sec.gov/Archives/edgar/data/111111/"))
        self.assertEqual(hits[1].accession, "0009876543-05-000456")

    def test_deal_conversion(self):
        hit = parse_form_index(self.INDEX, ["DEFM14A"])[0]
        deal = hit.to_deal()
        self.assertEqual(deal.target_name, "TARGET ONE INC")
        self.assertEqual(deal.extra["form_type"], "DEFM14A")

    def test_query_describe(self):
        q = DiscoveryQuery(2000, 2015, company_contains="bank", limit=50)
        self.assertIn("2000-2015", q.describe())
        self.assertIn("limit 50", q.describe())


class PageTrackingTests(unittest.TestCase):
    def test_page_breaks_from_page_markers(self):
        raw = ("First page text here.\n<PAGE>\nSecond page text here.\n"
               "<PAGE> 3\nThird page text here.")
        doc = normalise(raw)
        self.assertFalse(doc.pages_estimated)
        pages = {p.text.split()[0]: p.page for p in doc.paragraphs}
        self.assertEqual(pages["First"], 1)
        self.assertEqual(pages["Second"], 2)
        self.assertEqual(pages["Third"], 3)

    def test_standalone_number_pages_html(self):
        parts = []
        for n in range(20, 24):
            parts.append(f"<p>Body text for printed page number {n}.</p>")
            parts.append(f"<p>{n}</p>")
        doc = normalise("<html><body>" + "".join(parts) + "</body></html>")
        self.assertFalse(doc.pages_estimated)
        first_body = next(p for p in doc.paragraphs if "Body text" in p.text)
        self.assertEqual(first_body.page, 20)

    def test_estimated_pages_fallback(self):
        doc = normalise("word " * 2000)  # ~10k chars, no markers
        self.assertTrue(doc.pages_estimated)
        self.assertGreaterEqual(doc.paragraphs[-1].page, 1)

    def test_evidence_carries_location(self):
        with open(os.path.join(BENCH, "salary_com_2010.txt"),
                  encoding="utf-8") as fh:
            card = score_document(fh.read(), advisor_code="STIFEL")
        located = [e for e in card.fees.evidence + card.ties.evidence
                   if e.section]
        self.assertTrue(located, "evidence should carry section titles")
        self.assertIn("Opinion of Financial Advisor", located[0].section)
        desc = card.description()
        self.assertIn("COI_Material_Ties", desc)
        self.assertIn("Evidence in", desc)


class ParallelRunTests(unittest.TestCase):
    def test_parallel_matches_sequential(self):
        deals = [DealInput(row=i + 2, url=BUNDLED_SCHEME + name,
                           advisor_code=code)
                 for i, (name, code) in enumerate([
                     ("salary_com_2010.txt", "STIFEL"),
                     ("illuminet_2001.txt", "ROBERTSON-STEPHENS"),
                     ("biologic_2006.txt", "DRESNER"),
                     ("dianon_2002.txt", "JPM"),
                     ("raytel_2002.txt", "HOULIHAN-LOKEY"),
                 ])]
        pipe = Pipeline(Config(cache_dir=_tmp("coiscope_cache")))
        seq = pipe.run(deals, workers=1)
        par = pipe.run(deals, workers=4)
        self.assertEqual([(r.deal.row, r.card.fees_score, r.card.ties_score)
                          for r in seq],
                         [(r.deal.row, r.card.fees_score, r.card.ties_score)
                          for r in par])


class GuiImportTests(unittest.TestCase):
    def test_gui_module_imports_headless(self):
        # The desktop wrapper must import without pywebview installed.
        from coiscope import gui
        self.assertTrue(callable(gui.launch))

    def test_make_server_picks_free_port(self):
        from coiscope.server import make_server
        db = _tmp("coiscope_gui_srv.db")
        if os.path.exists(db):
            os.remove(db)
        httpd = make_server(port=0, config=Config(cache_dir=_tmp("cc")),
                            db_path=db)
        try:
            self.assertGreater(httpd.server_address[1], 0)
        finally:
            httpd.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
