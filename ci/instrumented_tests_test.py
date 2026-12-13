"""Tests for instrumented_tests.py. Run from the repository root:

    python3 -B -m unittest discover -s ci -p '*_test.py'
"""

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import instrumented_tests  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

SOURCE = """
package a

import org.junit.Test

// @Test in a comment doesn't count
/* @Test
   nor in a block comment */
class ATest {
    @Test fun one() {}

    @Test
    fun two() {}

    @org.junit.Test
    fun three() {}

    @TestParameter val notATest = 1
}
class TestApp
"""

JUNIT = """<?xml version="1.0" encoding="UTF-8"?>
<testsuites>
  <testsuite name="a.ATest" tests="3">
    <testcase classname="a.ATest" name="one"/>
    <testcase classname="a.ATest" name="two"><failure>boom</failure></testcase>
    <testcase classname="a.ATest" name="three"><skipped/></testcase>
  </testsuite>
</testsuites>
"""


class InstrumentedTestsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.sources = self.dir / "androidTest"
        self.results = self.dir / "results"
        (self.sources / "java/a").mkdir(parents=True)
        self.results.mkdir()
        (self.sources / "java/a/ATest.kt").write_text(SOURCE)
        (self.sources / "java/a/Helper.java").write_text("class H { @Test void x() {} }")
        (self.sources / "java/a/notes.txt").write_text("@Test @Test")

    def tearDown(self):
        self.tmp.cleanup()

    def run_check(self):
        summary = self.dir / "summary.md"
        with redirect_stdout(io.StringIO()):
            status = instrumented_tests.check(self.sources, self.results, summary)
        return status, summary.read_text()

    def test_counts_test_annotations_outside_comments(self):
        self.assertEqual(instrumented_tests.count_test_methods(self.sources), 4)

    def test_counts_executed_and_skipped_cases(self):
        (self.results / "merged.xml").write_text(JUNIT)
        self.assertEqual(instrumented_tests.executed_test_cases(self.results), (2, 1))

    def test_fails_when_fewer_tests_ran_than_declared(self):
        (self.results / "merged.xml").write_text(JUNIT)
        status, summary = self.run_check()
        self.assertEqual(status, 1)
        self.assertIn("| 4 | 2 | 1 |", summary)
        self.assertIn("2 fewer test(s) ran", summary)

    def test_passes_when_every_test_ran(self):
        (self.sources / "java/a/Helper.java").unlink()
        (self.results / "merged.xml").write_text(JUNIT.replace("<skipped/>", ""))
        status, summary = self.run_check()
        self.assertEqual(status, 0)
        self.assertIn("| 3 | 3 | 0 |", summary)
        self.assertNotIn("fewer", summary)

    def test_no_results_fails(self):
        status, _ = self.run_check()
        self.assertEqual(status, 1)

    def test_shard_count(self):
        self.assertEqual(instrumented_tests.shard_count(0), 1)
        self.assertEqual(instrumented_tests.shard_count(1), 1)
        self.assertEqual(instrumented_tests.shard_count(20), 1)
        self.assertEqual(instrumented_tests.shard_count(21), 2)
        self.assertEqual(instrumented_tests.shard_count(10_000), instrumented_tests.MAX_SHARDS)

    def test_shards_prints_nothing_for_one_shard(self):
        out = io.StringIO()
        with redirect_stdout(out):
            instrumented_tests.main(["shards", str(self.sources)])
        self.assertEqual(out.getvalue(), "\n")

    def test_the_app_declares_instrumented_tests(self):
        self.assertGreater(
            instrumented_tests.count_test_methods(ROOT / "app/src/androidTest"), 0
        )


if __name__ == "__main__":
    unittest.main()
