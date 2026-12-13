"""Tests for coverage_floor.py. Run from the repository root:

    python3 -B -m unittest discover -s ci -p '*_test.py'
"""

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coverage_floor  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

# Two records for Cache.kt (two test targets ran it): line 2 is covered by the second only.
LCOV = """SF:data/articles/src/main/kotlin/a/Cache.kt
FN:3,a/Cache::get
DA:1,1
DA:2,0
DA:3,4
LH:2
LF:3
end_of_record
SF:data/articles/src/main/kotlin/a/Cache.kt
DA:2,1
DA:3,0
end_of_record
SF:core/common/src/main/kotlin/b/Util.kt
DA:10,0
DA:11,0
DA:12,3
DA:13,0
end_of_record
"""


class CoverageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.report = self.dir / "lcov.dat"
        self.report.write_text(LCOV)

    def tearDown(self):
        self.tmp.cleanup()

    def floor(self, value, name="floor.txt"):
        path = self.dir / name
        path.write_text(f"# a comment\n\n{value}\n")
        return path

    def run_check(self, floor, base_floor=None):
        summary = self.dir / "summary.md"
        out = io.StringIO()
        problems = coverage_floor.check(self.report, floor, base_floor, summary, out)
        return problems, out.getvalue(), summary.read_text()

    def test_merges_records_of_the_same_file(self):
        files = coverage_floor.parse_lcov(LCOV)
        self.assertEqual(files["data/articles/src/main/kotlin/a/Cache.kt"], {1: 1, 2: 1, 3: 4})
        totals = coverage_floor.summarize(files)
        self.assertEqual(totals["data/articles"], (3, 3))
        self.assertEqual(totals["core/common"], (1, 4))
        self.assertEqual(totals[None], (4, 7))

    def test_passes_at_or_above_the_floor(self):
        problems, out, summary = self.run_check(self.floor("57.1"))
        self.assertEqual(problems, [])
        self.assertIn("4/7 lines, 57.14%", out)
        self.assertIn("| `core/common` | 4 | 1 | 25.0% |", summary)
        self.assertIn("| **All** | 7 | 4 | **57.1%** |", summary)

    def test_fails_below_the_floor(self):
        problems, _, _ = self.run_check(self.floor("60"))
        self.assertEqual(len(problems), 1)
        self.assertIn("below the floor of 60.0%", problems[0])

    def test_asks_to_raise_a_floor_well_below_coverage(self):
        problems, out, _ = self.run_check(self.floor("50"))
        self.assertEqual(problems, [])
        self.assertIn("raise", out)

    def test_fails_when_the_floor_is_lowered(self):
        problems, _, _ = self.run_check(self.floor("50"), self.floor("55", "base.txt"))
        self.assertEqual(len(problems), 1)
        self.assertIn("only rises", problems[0])

    def test_raising_the_floor_or_no_base_floor_passes(self):
        self.assertEqual(self.run_check(self.floor("55"), self.floor("50", "base.txt"))[0], [])
        self.assertEqual(self.run_check(self.floor("55"), self.dir / "missing.txt")[0], [])

    def test_fails_without_kotlin_line_data(self):
        self.report.write_text("SF:a/src/main/kotlin/A.kt\nend_of_record\nSF:b/B.java\nDA:1,1\nend_of_record\n")
        problems, _, _ = self.run_check(self.floor("0"))
        self.assertEqual(len(problems), 1)
        self.assertIn("nothing was instrumented", problems[0])

    def test_module_of(self):
        self.assertEqual(coverage_floor.module_of("feature/home/src/main/kotlin/a/B.kt"), "feature/home")
        self.assertEqual(coverage_floor.module_of("app/src/main/kotlin/A.kt"), "app")
        self.assertEqual(coverage_floor.module_of("bazel-out/k8/bin/app/BuildConfig.kt"), "bazel-out/k8/bin/app")

    def test_floor_file_must_hold_one_percentage(self):
        with self.assertRaises(ValueError):
            coverage_floor.read_floor(self.floor("1\n2"))
        with self.assertRaises(ValueError):
            coverage_floor.read_floor(self.floor("101"))

    def test_main_reports_errors(self):
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            status = coverage_floor.main(["coverage_floor.py", "check", str(self.report), str(self.floor("90"))])
        self.assertEqual(status, 1)
        self.assertIn("below the floor", err.getvalue())

    def test_the_repository_floor_file_is_valid(self):
        coverage_floor.read_floor(ROOT / "ci/coverage-floor.txt")


if __name__ == "__main__":
    unittest.main()
