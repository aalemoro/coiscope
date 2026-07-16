"""COIScope test suite (standard-library unittest; run: python -m unittest -v).

Covers text normalisation, section location, the two detectors against the
published benchmark disclosures, bank resolution, spreadsheet round-trips,
EDGAR URL handling (offline parts), agreement statistics, and an end-to-end
run of the local web server in demo mode.
"""

import io
import json
import os
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from coiscope import textutils, banks  # noqa: E402
from coiscope.config import Config  # noqa: E402
from coiscope.edgar import EdgarClient  # noqa: E402
from coiscope.excel_io import read_deals, write_results  # noqa: E402
from coiscope.pipeline import Pipeline, DealInput, BUNDLED_SCHEME  # noqa: E402
from coiscope.scoring import score_document  # noqa: E402
from coiscope.validation import (validate_benchmarks, AgreementStats,  # noqa: E402
                                 BENCHMARKS)

BENCH_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "coiscope", "benchmarks")


def bench_text(name: str) -> str:
    with open(os.path.join(BENCH_DIR, name), encoding="utf-8") as fh:
        return fh.read()


# ---------------------------------------------------------------------------
# Text utilities
# ---------------------------------------------------------------------------

class TextUtilsTests(unittest.TestCase):
    def test_html_to_text_paragraphs(self):
        html = ("<html><body><p>First paragraph.</p><div>Second "
                "<b>bold</b> paragraph.</div><script>skip()</script></body></html>")
        doc = textutils.normalise(html)
        self.assertEqual(doc.source_format, "html")
        joined = " ".join(p.text for p in doc.paragraphs)
        self.assertIn("First paragraph.", joined)
        self.assertIn("Second bold paragraph.", joined)
        self.assertNotIn("skip()", joined)

    def test_plaintext_page_markers_removed(self):
        raw = "Some text before\n<PAGE> 12\nand after the marker."
        doc = textutils.normalise(raw)
        self.assertNotIn("<PAGE>", doc.text)

    def test_hard_wrapped_paragraph_reflow(self):
        raw = "The Company has agreed\nto pay SNW a fee of\n$375,000 upon delivery.\n\nNext para."
        doc = textutils.normalise(raw)
        self.assertIn("agreed to pay SNW a fee of $375,000", doc.paragraphs[0].text)

    def test_sentence_split_protects_abbreviations(self):
        sents = textutils.split_sentences(
            "Genesys Software Systems, Inc. (\"Genesys\") was acquired. "
            "The fee was $1.3 million. It was creditable.")
        self.assertEqual(len(sents), 3)
        self.assertIn("Genesys Software Systems, Inc.", sents[0])

    def test_typographic_quotes_normalised(self):
        doc = textutils.normalise("The “fee” of ‘$1 million’ – creditable.")
        self.assertIn('"fee"', doc.text)
        self.assertIn("'$1 million'", doc.text)


# ---------------------------------------------------------------------------
# Bank profiles
# ---------------------------------------------------------------------------

class BankTests(unittest.TestCase):
    def test_resolve_by_code_exact_and_fuzzy(self):
        self.assertEqual(banks.resolve_by_code("JPM").key, "JPM")
        self.assertEqual(banks.resolve_by_code("HOULIHAN-LOKEY").key, "HL")
        self.assertEqual(banks.resolve_by_code("houlihan lokey").key, "HL")
        self.assertEqual(banks.resolve_by_code("CS-FB-CS").key, "CS")
        self.assertEqual(banks.resolve_by_code("UBS-INV-BANK").key, "UBS")
        self.assertIsNone(banks.resolve_by_code("TOTALLY-UNKNOWN-BANK-XYZ"))

    def test_detect_bank_in_text(self):
        text = ("The Company retained J.P. Morgan Securities LLC. In the "
                "ordinary course of their businesses, J.P. Morgan and its "
                "affiliates may actively trade the debt and equity securities.")
        profile, how = banks.detect_bank(text)
        self.assertEqual(profile.key, "JPM")
        self.assertIn(how, ("text", "text-multi"))

    def test_code_beats_text_ambiguity(self):
        text = "Goldman Sachs and J.P. Morgan both appear here."
        profile, how = banks.detect_bank(text, advisor_code="GS")
        self.assertEqual(profile.key, "GS")
        self.assertEqual(how, "code+text")

    def test_generic_fallback(self):
        profile, how = banks.detect_bank("No known bank mentioned at all.")
        self.assertEqual(profile.key, "GENERIC")
        self.assertEqual(how, "generic")

    def test_aliases_respect_word_boundaries(self):
        # "citizens"/"citing" must not match Citigroup's "Citi" alias, and
        # "bear the expenses" must not match Bear Stearns.
        text = ("The citizens of Delaware, citing the merger agreement, "
                "agreed that the Company would bear the expenses.")
        self.assertEqual(banks.detect_bank(text)[0].key, "GENERIC")

    def test_fo_writer_beats_mentioned_bank(self):
        # The FO writer is named many times; another profiled bank appearing
        # once (e.g. the acquirer's advisor) must not win or force ambiguity.
        text = ("Opinion of Lazard. " + "Lazard rendered its opinion. " * 6 +
                "Goldman Sachs acted as financial advisor to Parent.")
        profile, how = banks.detect_bank(text)
        self.assertEqual(profile.key, "LAZARD")
        self.assertEqual(how, "text")


# ---------------------------------------------------------------------------
# Benchmark disclosures (published human scores)
# ---------------------------------------------------------------------------

class BenchmarkTests(unittest.TestCase):
    def test_all_benchmarks_reproduce(self):
        for result in validate_benchmarks():
            with self.subTest(result.name):
                self.assertTrue(
                    result.passed,
                    f"{result.name}: expected fees={result.expected_fees} "
                    f"ties={result.expected_ties}, got fees={result.got_fees} "
                    f"ties={result.got_ties}")

    def test_salary_com_sub_items(self):
        card = score_document(bench_text("salary_com_2010.txt"),
                              advisor_code="STIFEL")
        self.assertEqual(card.fees.sub_items,
                         {"AMOUNT": True, "STRUCTURE": True, "RATIO": True})
        self.assertEqual(card.ties.sub_items,
                         {"PRIOR_DETAIL": True, "PAST_FEES": True, "FUTURE": True})
        self.assertTrue(card.opinion_section_found)

    def test_illuminet_structure_only(self):
        card = score_document(bench_text("illuminet_2001.txt"),
                              advisor_code="ROBERTSON-STEPHENS")
        self.assertFalse(card.fees.sub_items["AMOUNT"])
        self.assertTrue(card.fees.sub_items["STRUCTURE"])
        self.assertFalse(card.fees.sub_items["RATIO"])
        self.assertFalse(any(card.ties.sub_items.values()))
        self.assertTrue(card.ties.general_found)

    def test_biologic_vague_prior_not_detailed(self):
        card = score_document(bench_text("biologic_2006.txt"),
                              advisor_code="DRESNER")
        self.assertFalse(card.ties.sub_items["PRIOR_DETAIL"],
                         "vague 'consideration of business acquisitions' "
                         "must not count as detailed prior relationship")
        self.assertEqual(card.fees_score, 3)

    def test_strict_past_fees_configuration(self):
        cfg = Config(count_unquantified_past_fees=False)
        card = score_document(bench_text("dianon_2002.txt"),
                              advisor_code="JPM", config=cfg)
        self.assertFalse(card.ties.sub_items["PAST_FEES"])
        self.assertEqual(card.ties_score, 1)  # generic description floor

    def test_html_rendering_scores_identically(self):
        text = bench_text("salary_com_2010.txt")
        html = "<html><body>" + "".join(
            f"<p>{p}</p>" for p in text.split("\n\n")) + "</body></html>"
        card_txt = score_document(text, advisor_code="STIFEL")
        card_html = score_document(html, advisor_code="STIFEL")
        self.assertEqual(card_txt.fees_score, card_html.fees_score)
        self.assertEqual(card_txt.ties_score, card_html.ties_score)

    def test_long_document_needle_in_haystack(self):
        filler = "\n\n".join(
            f"Filler paragraph {i} discussing the merger background, the "
            f"special meeting, appraisal rights and other routine matters "
            f"that a definitive proxy statement typically contains." for i in range(150))
        long_doc = filler + "\n\n" + bench_text("salary_com_2010.txt") + "\n\n" + filler
        card = score_document(long_doc, advisor_code="STIFEL")
        self.assertEqual(card.fees_score, 3)
        self.assertEqual(card.ties_score, 3)

    def test_no_disclosure_scores_zero_with_flag(self):
        card = score_document(
            "Opinion of the Financial Advisor\n\n"
            "The board considered various strategic alternatives during the "
            "special meeting held in March.")
        self.assertEqual(card.fees_score, 0)
        self.assertEqual(card.ties_score, 0)
        self.assertIsNone(card.coi_score)
        self.assertIn("NO_COI_DISCLOSURE_FOUND", card.flags)


# ---------------------------------------------------------------------------
# EDGAR client (offline behaviour)
# ---------------------------------------------------------------------------

class EdgarOfflineTests(unittest.TestCase):
    def test_url_normalisation(self):
        c = EdgarClient(Config(cache_dir="/tmp/coiscope_test_cache"))
        self.assertEqual(
            c._normalise_url("http://www.sec.gov/Archives/x.htm"),
            "https://www.sec.gov/Archives/x.htm")
        self.assertEqual(
            c._normalise_url("/Archives/edgar/data/1/2/x.htm"),
            "https://www.sec.gov/Archives/edgar/data/1/2/x.htm")

    def test_primary_document_extraction(self):
        submission = (
            "<SEC-DOCUMENT>x\n<DOCUMENT>\n<TYPE>DEFM14A\n<SEQUENCE>1\n"
            "<TEXT>\nThe proxy body with the opinion of the financial advisor."
            "\n</TEXT>\n</DOCUMENT>\n<DOCUMENT>\n<TYPE>EX-99.1\n<TEXT>exhibit"
            "\n</TEXT>\n</DOCUMENT>")
        body = EdgarClient._extract_primary_document(submission)
        self.assertIn("proxy body", body)
        self.assertNotIn("exhibit", body)


# ---------------------------------------------------------------------------
# Spreadsheet I/O
# ---------------------------------------------------------------------------

class ExcelTests(unittest.TestCase):
    def _sample_xlsx_bytes(self) -> bytes:
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["seclink", "SEClink", "date_announced", "target_name",
                   "acquirer_name", "target_advisors", "target_FO_advisor",
                   "acquiror_FO_advisor"])
        ws.append(["https://www.sec.gov/Archives/edgar/data/1/2/a.htm", None,
                   "2005-06-01", "Alpha Corp", "Beta Inc", None, "JPM", None])
        ws.append([None, None, "2006-01-01", "NoLink Co", "Gamma", None, "GS", None])
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    def test_read_deals_header_mapping(self):
        deals = read_deals(self._sample_xlsx_bytes(), filename="sample.xlsx")
        self.assertEqual(len(deals), 2)
        self.assertEqual(deals[0].target_name, "Alpha Corp")
        self.assertEqual(deals[0].advisor_code, "JPM")
        self.assertTrue(deals[0].url.startswith("https://www.sec.gov"))
        self.assertEqual(deals[1].url, "")

    def test_write_results_roundtrip(self):
        import openpyxl
        pipeline = Pipeline(Config(cache_dir="/tmp/coiscope_test_cache"))
        deals = [DealInput(row=2, url=BUNDLED_SCHEME + "salary_com_2010.txt",
                           target_name="Salary.com", advisor_code="STIFEL")]
        results = pipeline.run(deals)
        out = "/tmp/coiscope_test_out.xlsx"
        write_results(out, results, pipeline.run_manifest())
        wb = openpyxl.load_workbook(out)
        ws = wb["Scores"]
        headers = [c.value for c in ws[1]]
        self.assertIn("COI_Contingent_Fees", headers)
        row = [c.value for c in ws[2]]
        self.assertEqual(row[headers.index("COI_Contingent_Fees")], 3)
        self.assertEqual(row[headers.index("COI_Material_Ties")], 3)
        self.assertIn("Run Info", wb.sheetnames)


# ---------------------------------------------------------------------------
# Agreement statistics
# ---------------------------------------------------------------------------

class StatsTests(unittest.TestCase):
    def test_perfect_agreement_kappa(self):
        s = AgreementStats()
        for v in (1, 2, 3, 3, 2, 1):
            s.add(v, v)
        self.assertEqual(s.exact_rate, 1.0)
        self.assertEqual(s.cohens_kappa(), 1.0)

    def test_partial_agreement(self):
        s = AgreementStats()
        s.add(3, 3); s.add(2, 3); s.add(1, 1); s.add(2, 2)
        self.assertAlmostEqual(s.exact_rate, 0.75)
        self.assertAlmostEqual(s.within_one_rate, 1.0)
        self.assertIsNotNone(s.cohens_kappa())


# ---------------------------------------------------------------------------
# Web server end-to-end (demo mode, no network)
# ---------------------------------------------------------------------------

class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tempfile
        from coiscope import server as srv
        cls.srv = srv
        cls.db_path = os.path.join(tempfile.gettempdir(), "coiscope_srv_test.db")
        if os.path.exists(cls.db_path):
            os.remove(cls.db_path)
        cls.httpd = srv.make_server(
            port=0, config=Config(cache_dir="/tmp/coiscope_test_cache"),
            db_path=cls.db_path)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.srv.STATE.db.close()

    def _get(self, path):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}") as r:
            ctype = r.headers.get("Content-Type", "")
            data = r.read()
        return (json.loads(data) if "json" in ctype else data), ctype

    def _post(self, path, body=b"", headers=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", data=body,
            headers=headers or {}, method="POST")
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())

    def test_full_demo_run(self):
        page, ctype = self._get("/")
        self.assertIn("text/html", ctype)
        self.assertIn(b"COIScope", page)

        state, _ = self._get("/api/state")
        self.assertIn("ruleset", state)
        self.assertIn("db", state)

        res = self._post("/api/demo")
        self.assertEqual(res["created"], 7)
        self.assertEqual(res["db"]["deals"], 7)
        # merging again creates nothing new (deduplication)
        res2 = self._post("/api/demo")
        self.assertEqual(res2["created"], 0)
        self.assertEqual(res2["existing"], 7)

        self._post("/api/run", json.dumps({"only_pending": True}).encode())
        for _ in range(150):
            prog, _ = self._get("/api/progress")
            if not prog["running"] and prog["db"]["scored"] >= 7:
                break
            time.sleep(0.1)
        rows, _ = self._get("/api/results")
        by_target = {r["target"]: r for r in rows["rows"]}
        self.assertEqual(by_target["Salary.com, Inc."]["fees"], 3)
        self.assertEqual(by_target["Salary.com, Inc."]["ties"], 3)
        self.assertEqual(by_target["Illuminet Holdings, Inc."]["fees"], 1)
        self.assertEqual(by_target["Bio-Logic Systems Corp."]["ties"], 1)
        self.assertEqual(by_target["Raytel Medical Corp."]["fees"], 3)
        self.assertIn("NO_COI_DISCLOSURE_FOUND",
                      by_target["Guilford Mills, Inc."]["flags"])
        self.assertTrue(by_target["Salary.com, Inc."]["description"])

        deal_id = by_target["Salary.com, Inc."]["id"]
        detail, _ = self._get(f"/api/deal?id={deal_id}")
        self.assertEqual(detail["analysis"]["scores"]["COI_Contingent_Fees"], 3)
        self.assertTrue(detail["analysis"]["fees"]["evidence"])
        self.assertIn("section", detail["analysis"]["fees"]["evidence"][0])

        export, ctype = self._get("/api/export")
        self.assertIn("spreadsheetml", ctype)
        self.assertGreater(len(export), 4000)

        bench, _ = self._get("/api/validate")
        self.assertTrue(bench["all_passed"])

        # discovery endpoint validates input without touching the network
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/discover",
            data=json.dumps({"year_from": 2010, "year_to": 2005}).encode(),
            method="POST")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req)
        self.assertEqual(ctx.exception.code, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
