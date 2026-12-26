"""The commands, run in-process in an empty directory."""

import io
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import openpyxl

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from coiscope import cli  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OFFLINE = os.path.join(ROOT, "examples", "offline_demo.csv")
SAMPLE = os.path.join(ROOT, "examples", "sample_deals.csv")


class CommandCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        # Windows keeps a file that is still open; nothing here needs it gone.
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.dir)

    def run_command(self, *argv, encoding="utf-8"):
        """Status and what was printed, through a stream of that encoding."""
        raw_out, raw_err = io.BytesIO(), io.BytesIO()
        out = io.TextIOWrapper(raw_out, encoding=encoding)
        err = io.TextIOWrapper(raw_err, encoding=encoding)
        with mock.patch.object(sys, "stdout", out), \
                mock.patch.object(sys, "stderr", err):
            try:
                status = cli.main(list(argv))
            except SystemExit as stop:
                status = stop.code
            out.flush()
            err.flush()
        return (status, raw_out.getvalue().decode(encoding),
                raw_err.getvalue().decode(encoding))


class OfflineCommandTests(CommandCase):
    def test_validate_reports_the_eight_packaged_cases(self):
        status, out, _ = self.run_command("validate")
        self.assertEqual(status, 0)
        self.assertEqual(sum(line.startswith("PASS") for line in out.splitlines()), 8)
        self.assertNotIn("FAIL", out)
        self.assertTrue(out.rstrip().endswith("All benchmarks reproduced."))

    def test_run_on_the_packaged_documents_and_export(self):
        status, out, _ = self.run_command(
            "run", "-i", OFFLINE, "-o", "scored.xlsx",
            "--email", "you@university.edu")
        self.assertEqual(status, 0)
        lines = out.splitlines()
        self.assertIn("3 deals from", lines[0])
        # Workers finish in any order: compare what follows "] ".
        self.assertEqual(sorted(l.split("] ", 1)[1] for l in lines[1:4]), [
            "row 2  Salary.com Inc                         fees 3  ties 3  [high]",
            "row 3  Illuminet Holdings Inc                 fees 1  ties 1  [high]",
            "row 4  Bio-Logic Systems Corp                 fees 3  ties 1  [high]"])
        self.assertEqual(lines[-1], "Done: 3/3 scored → scored.xlsx")

        status, out, _ = self.run_command("export-db", "-o", "all.xlsx",
                                          "--only-scored")
        self.assertEqual(status, 0)
        sheet = openpyxl.load_workbook("all.xlsx")["Scores"]
        self.assertEqual(sheet.max_row, 4)

    def test_limit_offset_and_no_db(self):
        status, out, _ = self.run_command(
            "run", "-i", OFFLINE, "-o", "two.xlsx", "--email",
            "you@university.edu", "--offset", "1", "--limit", "1", "--no-db")
        self.assertEqual(status, 0)
        self.assertIn("Illuminet", out)
        self.assertNotIn("Salary.com", out)
        self.assertIn("Done: 1/1 scored", out)
        self.assertFalse(os.path.exists("coiscope.db"))


class ContactTests(CommandCase):
    def test_commands_that_go_to_edgar_refuse_without_a_contact(self):
        for argv in (("run", "-i", SAMPLE, "-o", "scored.xlsx"),
                     ("discover", "--from", "2010", "--to", "2010"),
                     ("score-url", "https://www.sec.gov/Archives/edgar/data/"
                                   "1105360/000119312510204018/dsc14d9.htm")):
            status, out, err = self.run_command(*argv)
            self.assertEqual(status, 2, argv)
            self.assertIn("required", err)
        self.assertFalse(os.path.exists("scored.xlsx"))


class EncodingTests(CommandCase):
    """Output sent to a file on Windows is cp1252, which has no arrow."""

    def test_an_arrow_the_terminal_cannot_show_does_not_stop_the_command(self):
        status, out, _ = self.run_command(
            "run", "-i", OFFLINE, "-o", "scored.xlsx",
            "--email", "you@university.edu", encoding="cp1252")
        self.assertEqual(status, 0)
        self.assertIn("Done: 3/3 scored ? scored.xlsx", out)
        self.assertTrue(os.path.exists("scored.xlsx"))

        status, out, _ = self.run_command("export-db", "-o", "all.xlsx",
                                          encoding="cp1252")
        self.assertEqual(status, 0)
        self.assertIn("Database exported ? all.xlsx", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
