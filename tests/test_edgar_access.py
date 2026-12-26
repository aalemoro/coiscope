"""How the EDGAR client behaves towards the SEC, without touching the network.

``urllib.request.urlopen`` and the clock are replaced, so these tests say
what would be sent, how often, and what is kept, and nothing leaves the
machine.
"""

import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from coiscope import edgar  # noqa: E402
from coiscope.config import Config  # noqa: E402
from coiscope.edgar import EdgarClient, EdgarError  # noqa: E402
from coiscope.pipeline import DealInput, Pipeline  # noqa: E402

DOC = "https://www.sec.gov/Archives/edgar/data/1105360/000119312510204018/dsc14d9.htm"
FOLDER = "https://www.sec.gov/Archives/edgar/data/1105360/000119312510204018"


class FakeResponse:
    def __init__(self, body: bytes, ctype: str = "text/html"):
        self._body = body
        self.headers = {"Content-Type": ctype}

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeEdgar:
    """Stands in for ``urlopen``: answers from a table, records the requests."""

    def __init__(self, pages: dict, failures: list = ()):
        self.pages = pages
        self.failures = list(failures)    # status codes to answer first
        self.requests = []

    def __call__(self, request, timeout=None):
        self.requests.append(request)
        if self.failures:
            code = self.failures.pop(0)
            raise urllib.error.HTTPError(request.full_url, code, "refused",
                                         {}, io.BytesIO(b""))
        if request.full_url not in self.pages:
            raise urllib.error.HTTPError(request.full_url, 404, "not found",
                                         {}, io.BytesIO(b""))
        return FakeResponse(self.pages[request.full_url].encode("utf-8"))


class ClientCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        # No test may wait for real: the clock only moves when asked to sleep.
        self.now = 0.0
        self.slept = []

        def sleep(seconds):
            self.slept.append(seconds)
            self.now += seconds

        for name, stand_in in (("sleep", sleep), ("monotonic", lambda: self.now)):
            patcher = mock.patch.object(edgar.time, name, stand_in)
            patcher.start()
            self.addCleanup(patcher.stop)

    def client(self, **settings) -> EdgarClient:
        settings.setdefault("contact", "reader@university.example")
        return EdgarClient(Config(cache_dir=self.dir.name, **settings))

    def serve(self, pages: dict, failures: list = ()) -> FakeEdgar:
        fake = FakeEdgar(pages, failures)
        patcher = mock.patch.object(edgar.urllib.request, "urlopen", fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        return fake


class ContactTests(ClientCase):
    def test_nothing_is_requested_without_a_contact(self):
        fake = self.serve({DOC: "<html><p>text</p></html>"})
        for contact in ("", "   "):
            with self.assertRaises(EdgarError) as caught:
                self.client(contact=contact).fetch(DOC)
            self.assertIn("contact", str(caught.exception))
        self.assertEqual(fake.requests, [])

    def test_the_pipeline_reports_it_as_an_error_of_the_deal(self):
        fake = self.serve({DOC: "<html><p>text</p></html>"})
        pipeline = Pipeline(Config(cache_dir=self.dir.name))
        result = pipeline.process_deal(DealInput(row=2, url=DOC))
        self.assertEqual(result.status, "error")
        self.assertIn("contact e-mail is required", result.error)
        self.assertEqual(fake.requests, [])

    def test_a_cached_document_needs_no_contact(self):
        fake = self.serve({DOC: "<html><p>the proxy</p></html>"})
        self.client().fetch(DOC)
        self.assertEqual(len(fake.requests), 1)
        again = self.client(contact="").fetch(DOC)
        self.assertTrue(again.from_cache)
        self.assertIn("the proxy", again.content)
        self.assertEqual(len(fake.requests), 1)

    def test_the_user_agent_carries_the_contact_and_no_made_up_address(self):
        fake = self.serve({DOC: "x"})
        self.client(contact=" reader@university.example ").fetch(DOC)
        agent = fake.requests[0].get_header("User-agent")
        self.assertEqual(agent, "COIScope academic research reader@university.example")
        self.assertNotIn("example.com", Config().user_agent())


class PaceTests(ClientCase):
    def spacing(self, rate: float, requests: int = 6) -> float:
        client = self.client(requests_per_second=rate)
        self.now = 100.0
        self.slept.clear()
        start = self.now
        for _ in range(requests):
            client._throttle()
        return (self.now - start) / (requests - 1)

    def test_default_is_five_a_second(self):
        self.assertEqual(Config().requests_per_second, 5.0)
        self.assertAlmostEqual(self.spacing(5.0), 0.2)

    def test_a_setting_above_the_sec_ceiling_is_brought_down_to_it(self):
        self.assertEqual(edgar.SEC_MAX_REQUESTS_PER_SECOND, 10.0)
        for asked in (10.0, 12.0, 50.0, 1000.0):
            self.assertAlmostEqual(self.spacing(asked), 0.1, msg=str(asked))

    def test_slow_settings_are_kept(self):
        self.assertAlmostEqual(self.spacing(2.0), 0.5)
        self.assertAlmostEqual(self.spacing(0.1), 2.0)   # floor of one per 2 s

    def test_no_wait_when_enough_time_has_passed(self):
        client = self.client(requests_per_second=5.0)
        self.now = 50.0
        client._throttle()
        self.now += 3.0
        self.slept.clear()
        client._throttle()
        self.assertEqual(self.slept, [])


class FetchTests(ClientCase):
    def test_refusals_are_retried_with_longer_waits_and_then_cached(self):
        fake = self.serve({DOC: "<html><p>the proxy</p></html>"},
                          failures=[429, 403, 503])
        filing = self.client().fetch(DOC)
        self.assertFalse(filing.from_cache)
        self.assertEqual(len(fake.requests), 4)
        backoff = [s for s in self.slept if s >= 1.0]
        self.assertEqual(backoff, [1.0, 2.0, 4.0])
        self.assertTrue(self.client().fetch(DOC).from_cache)
        self.assertEqual(len(fake.requests), 4)

    def test_it_gives_up_after_the_configured_retries(self):
        fake = self.serve({DOC: "x"}, failures=[429] * 10)
        with self.assertRaises(EdgarError):
            self.client(max_retries=2).fetch(DOC)
        self.assertEqual(len(fake.requests), 3)

    def test_a_missing_document_is_not_retried(self):
        fake = self.serve({})
        with self.assertRaises(EdgarError) as caught:
            self.client().fetch(DOC)
        self.assertIn("HTTP 404", str(caught.exception))
        self.assertEqual(len(fake.requests), 1)

    def test_a_full_submission_gives_its_main_document(self):
        url = "https://www.sec.gov/Archives/edgar/data/1002119/0001012870-01-502522.txt"
        submission = ("<SEC-DOCUMENT>\n<DOCUMENT>\n<TYPE>EX-99.1\n<TEXT>\n"
                      + "an exhibit " * 400 + "\n</TEXT>\n</DOCUMENT>\n"
                      "<DOCUMENT>\n<TYPE>DEFM14A\n<TEXT>\nOPINION OF THE "
                      "FINANCIAL ADVISOR\n</TEXT>\n</DOCUMENT>\n")
        self.serve({url: submission})
        content = self.client().fetch(url).content
        self.assertIn("OPINION OF THE FINANCIAL ADVISOR", content)
        self.assertNotIn("an exhibit", content)


class ResolveTests(ClientCase):
    LISTING = json.dumps({"directory": {"item": [
        {"name": "0001193125-10-204018-index.htm", "size": "9000"},
        {"name": "dex99a1.htm", "size": "900000"},
        {"name": "g12345.jpg", "size": "50000"},
        {"name": "dsc14d9.htm", "size": "400000"},
        {"name": "cover.htm", "size": "700000"},
    ]}})

    def setUp(self):
        super().setUp()
        self.fake = self.serve({FOLDER + "/index.json": self.LISTING})

    def test_a_document_link_is_left_alone(self):
        self.assertEqual(self.client().resolve(DOC), DOC)
        self.assertEqual(self.fake.requests, [])

    def test_a_folder_gives_the_filing_not_the_largest_exhibit(self):
        for link in (FOLDER, FOLDER + "/",
                     FOLDER + "/0001193125-10-204018-index.htm",
                     "https://www.sec.gov/Archives/edgar/data/1105360/"
                     "0001193125-10-204018-index.htm"):
            self.assertEqual(self.client().resolve(link), DOC, link)

    def test_without_a_telling_name_the_largest_document_wins(self):
        listing = json.dumps({"directory": {"item": [
            {"name": "a.htm", "size": "100"}, {"name": "b.htm", "size": "900"},
            {"name": "ex-99.htm", "size": "5000"}]}})
        self.fake.pages[FOLDER + "/index.json"] = listing
        self.assertEqual(self.client().resolve(FOLDER), FOLDER + "/b.htm")

    def test_a_folder_with_nothing_to_read_is_an_error(self):
        self.fake.pages[FOLDER + "/index.json"] = json.dumps(
            {"directory": {"item": [{"name": "g1.jpg", "size": "5"}]}})
        with self.assertRaises(EdgarError):
            self.client().resolve(FOLDER)

    def test_links_that_are_not_links_are_refused(self):
        for link in ("", "   ", "see proxy", "ftp://sec.gov/x"):
            with self.assertRaises(EdgarError):
                self.client().resolve(link)


if __name__ == "__main__":
    unittest.main(verbosity=2)
