"""What the README states, checked against the code.

Outputs shown in the README are produced again and compared; numbers it
gives are counted; commands and files it names must exist.
"""

import io
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from coiscope import RULESET_VERSION, cli  # noqa: E402
from coiscope.banks import PROFILES  # noqa: E402
from coiscope.db import CoiDatabase  # noqa: E402
from coiscope.server import _demo_deals  # noqa: E402
from coiscope.validation import BENCHMARKS, REGRESSIONS  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts: str) -> str:
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


README = read("README.md")


def shown_output(marker: str):
    """The command and the output of the block that follows a marker."""
    match = re.search(r"<!-- output: %s -->\n```text\n\$ ([^\n]+)\n(.*?)\n```"
                      % re.escape(marker), README, re.DOTALL)
    assert match, marker
    return match.group(1), match.group(2)


class InADirectoryOfItsOwn(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.addCleanup(os.chdir, os.getcwd())
        shutil.copytree(os.path.join(ROOT, "examples"),
                        os.path.join(self.dir, "examples"))
        os.chdir(self.dir)

    def printed(self, command: str) -> str:
        words = command.split()
        self.assertEqual(words[0], "coiscope")
        out = io.StringIO()
        with mock.patch.object(sys, "stdout", out):
            status = cli.main(words[1:])
        self.assertEqual(status, 0, command)
        return out.getvalue().rstrip("\n")


class ShownOutputTests(InADirectoryOfItsOwn):
    def test_validate(self):
        command, shown = shown_output("coiscope validate")
        self.assertEqual(command, "coiscope validate")
        self.assertEqual(self.printed(command), shown)

    def test_run_on_the_packaged_documents(self):
        command, shown = shown_output("coiscope run")
        self.assertIn("examples/offline_demo.csv", command)
        printed = self.printed(command).split("\n")
        shown = shown.split("\n")

        def without_order(lines):
            # "[2/3] row 4 ..." -> "row 4 ...": workers finish in any order.
            return sorted(re.sub(r"^\[\d+/\d+\] ", "", line) for line in lines)

        self.assertEqual(printed[0], shown[0])
        self.assertEqual(without_order(printed[1:4]), without_order(shown[1:4]))
        self.assertEqual(printed[4:], shown[4:])
        self.assertTrue(os.path.exists("scored.xlsx"))

    def test_the_python_example_runs_on_the_demo_deals(self):
        match = re.search(r"### Python API\n\n```python\n(.*?)\n```", README,
                          re.DOTALL)
        self.assertIsNotNone(match)
        database = CoiDatabase("coiscope.db")
        database.upsert_many(_demo_deals(), source="spreadsheet")
        database.close()
        out = io.StringIO()
        with mock.patch.object(sys, "stdout", out):
            exec(compile(match.group(1), "README.md", "exec"), {})
        lines = out.getvalue().splitlines()
        # The first demo deal is the Salary.com example, scored 3 and 3.
        self.assertEqual(lines[0], "3 3 1.0")
        self.assertTrue(lines[1].startswith("COI_Contingent_Fees = 3/3"))
        self.assertTrue(any(line.startswith("[AMOUNT · ") for line in lines))


class StatedFactsTests(unittest.TestCase):
    def test_numbers(self):
        self.assertEqual(len(PROFILES), 39)
        self.assertEqual(README.count("39 bank profiles"), 1)
        self.assertIn("39 per-bank template profiles", README)
        self.assertEqual((len(BENCHMARKS), len(REGRESSIONS)), (3, 5))
        self.assertIn("three published example disclosures", README)
        self.assertIn("five regression cases", README)
        self.assertEqual(len(_demo_deals()), 7)
        self.assertIn("seven of the eight packaged documents", README)
        self.assertIn("`%s`" % RULESET_VERSION, README)
        self.assertIn("39\n   profiles", read("docs", "METHODOLOGY.md"))

    def test_every_command_named_exists(self):
        # At the start of a line of a code block, after "$ " or in backticks.
        named = set(re.findall(r"(?m)(?:^|`|\$ )coiscope ([a-z][a-z-]+)", README))
        with self.assertRaises(SystemExit), \
                mock.patch.object(sys, "stdout", io.StringIO()) as out:
            cli.main(["--help"])
        offered = set(re.search(r"\{([a-z,-]+)\}", out.getvalue())
                      .group(1).split(","))
        self.assertEqual(named - offered, set())
        self.assertEqual(offered - named, set(), "a command is not documented")

    def test_files_and_pictures_named_exist(self):
        for path in re.findall(r"\]\(((?:docs|examples|coiscope)/[^)#]+)\)", README):
            self.assertTrue(os.path.exists(os.path.join(ROOT, path)), path)
        for path in re.findall(r'src="((?:docs|coiscope)/[^"]+)"', README):
            self.assertTrue(os.path.exists(os.path.join(ROOT, path)), path)
        for path in ("Start COIScope.command", "Start COIScope.bat",
                     "packaging/build_macos_app.sh",
                     ".github/scripts/check-commands.sh", "LICENSE"):
            self.assertTrue(os.path.exists(os.path.join(ROOT, path)), path)

    def test_addresses_point_at_this_repository(self):
        for text in (README, read("pyproject.toml")):
            self.assertNotIn("alessandrogaudio03-wq", text)
        self.assertIn("git clone https://github.com/aalemoro/coiscope.git", README)
        self.assertIn('"https://github.com/aalemoro/coiscope"', read("pyproject.toml"))

    def test_the_last_line(self):
        lines = README.rstrip("\n").split("\n")
        self.assertEqual(lines[-1], "Built with AI assistance.")
        self.assertEqual(lines[-2], "")
        self.assertTrue(lines[-3].startswith("[MIT](LICENSE) © 2026 Alessandro Gaudio"))
        self.assertTrue(README.endswith("Built with AI assistance.\n"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
