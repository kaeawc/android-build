"""Tests for test_rss.py. Run from the repository root:

    python3 -B -m unittest discover -s ci -p '*_test.py'
"""

import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_rss  # noqa: E402


def log(kib):
    return "JUnit4 Test Runner\n..\nOK (2 tests)\n%s VmHWM:\t  %d kB\n" % (test_rss.MARKER, kib)


class TestRss(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def write(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def run_main(self, *extra):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": ""}):
            with redirect_stdout(out), redirect_stderr(err):
                code = test_rss.main(["test_rss.py", str(self.root), *extra])
        return code, out.getvalue(), err.getvalue()

    def test_passes_under_the_ceiling(self):
        self.write("core/model/tests/test.log", log(300 * 1024))
        self.write("data/articles/tests/shard_1_of_2/test.log", log(700 * 1024))
        self.write("data/articles/tests/shard_2_of_2/test.log", log(650 * 1024))
        code, out, err = self.run_main()
        self.assertEqual(code, 0, err)
        self.assertIn("| `//data/articles:tests (shard_1_of_2)` | 700 |", out)
        self.assertIn("3 test JVMs measured.", out)
        # Largest first.
        self.assertLess(out.index("shard_1_of_2"), out.index("//core/model:tests"))

    def test_fails_over_the_ceiling(self):
        self.write("core/model/tests/test.log", log(1100 * 1024))
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("//core/model:tests: peak RSS 1100 MiB is over 1024 MiB", err)

    def test_ceiling_is_configurable(self):
        self.write("core/model/tests/test.log", log(600 * 1024))
        code, _, err = self.run_main("--max-mib", "512")
        self.assertEqual(code, 1)
        self.assertIn("over 512 MiB", err)

    def test_fails_when_a_log_has_no_peak(self):
        self.write("core/model/tests/test.log", log(300 * 1024))
        self.write("core/common/tests/test.log", "JUnit4 Test Runner\nOK (1 test)\n")
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("//core/common:tests: test.log has no peak RSS line", err)

    def test_fails_without_logs(self):
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("no module test logs", err)

    def test_ignores_other_targets(self):
        self.write("core/model/tests/test.log", log(300 * 1024))
        self.write("bazel/scripts/sync_versions_test/test.log", "no marker here\n")
        self.write("core/model/tests/test.outputs/test.log", "nested, not a target\n")
        code, out, err = self.run_main()
        self.assertEqual(code, 0, err)
        self.assertIn("1 test JVMs measured.", out)

    def test_takes_the_largest_reported_value(self):
        self.write("core/model/tests/test.log", log(200 * 1024) + log(400 * 1024))
        self.assertEqual(test_rss.collect(self.root), [("//core/model:tests", 400 * 1024)])


if __name__ == "__main__":
    unittest.main()
