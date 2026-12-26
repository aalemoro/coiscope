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


if __name__ == "__main__":
    unittest.main(verbosity=2)
