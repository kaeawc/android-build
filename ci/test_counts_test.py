"""Tests for test_counts.py. Run from the repository root:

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
import test_counts  # noqa: E402

# Bazel's JUnit XML for a module's suite: one <testsuite> per test class, flat test cases.
BAZEL_SHARD_1 = """<?xml version='1.0' encoding='UTF-8'?>
<testsuites>
  <testsuite name='androidbuild.bazeltests.data.articles.ModuleTests' tests='0'>
    <properties/>
    <system-out/><system-err/>
  </testsuite>
  <testsuite name='a.CacheTest' tests='2'>
    <properties/>
    <testcase name='reads' classname='a.CacheTest' time='0.1'/>
    <testcase name='writes' classname='a.CacheTest' time='0.1'><skipped/></testcase>
    <system-out/><system-err/>
  </testsuite>
</testsuites>
"""

BAZEL_SHARD_2 = """<?xml version='1.0' encoding='UTF-8'?>
<testsuites>
  <testsuite name='a.RepoTest' tests='1'>
    <testcase name='loads' classname='a.RepoTest' time='0.1'/>
  </testsuite>
</testsuites>
"""

BAZEL_CORE = """<?xml version='1.0' encoding='UTF-8'?>
<testsuites>
  <testsuite name='b.ModelTest' tests='1'>
    <testcase name='`parses a date`' classname='b.ModelTest' time='0.1'/>
  </testsuite>
</testsuites>
"""


def gradle_xml(classname, *names, skipped=()):
    cases = "".join(
        '<testcase name="%s" classname="%s" time="0.1">%s</testcase>'
        % (name, classname, "<skipped/>" if name in skipped else "")
        for name in names
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<testsuite name="%s" tests="%d">%s</testsuite>\n'
        % (classname, len(names), cases)
    )


class TestCountsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.bazel = root / "bazel-testlogs"
        self.gradle = root / "repo"
        self.write(self.bazel / "data/articles/tests/shard_1_of_2/test.xml", BAZEL_SHARD_1)
        self.write(self.bazel / "data/articles/tests/shard_2_of_2/test.xml", BAZEL_SHARD_2)
        self.write(self.bazel / "core/model/tests/test.xml", BAZEL_CORE)
        results = self.gradle / "data/articles/build/test-results/testDebugUnitTest"
        self.write(
            results / "TEST-a.CacheTest.xml",
            gradle_xml("a.CacheTest", "reads", "writes", skipped=("writes",)),
        )
        self.write(results / "TEST-a.RepoTest.xml", gradle_xml("a.RepoTest", "loads"))
        self.write(
            self.gradle / "core/model/build/test-results/test/TEST-b.ModelTest.xml",
            gradle_xml("b.ModelTest", "`parses a date`"),
        )

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def write(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def run_main(self):
        out, err = io.StringIO(), io.StringIO()
        summary = Path(self.tmp.name) / "summary.md"
        with (
            redirect_stdout(out),
            redirect_stderr(err),
            mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(summary)}),
        ):
            code = test_counts.main(["test_counts.py", str(self.bazel), str(self.gradle)])
        return code, out.getvalue(), err.getvalue(), summary.read_text() if summary.exists() else ""

    def test_passes_when_both_builds_ran_the_same_tests(self):
        code, out, err, summary = self.run_main()
        self.assertEqual(code, 0, err)
        self.assertIn("same 4 unit tests", out)
        self.assertIn("| `data/articles` | 3 | 3 | ok |", summary)
        self.assertIn("| `core/model` | 1 | 1 | ok |", summary)
        self.assertIn("Skipped: 1 under Bazel, 1 under Gradle.", summary)

    def test_fails_when_bazel_misses_a_test_class(self):
        (self.bazel / "data/articles/tests/shard_2_of_2/test.xml").unlink()
        code, _, err, summary = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("data/articles: only Gradle ran 1 test case(s):", err)
        self.assertIn("a.RepoTest.loads", err)
        self.assertIn("| `data/articles` | 2 | 3 | differs |", summary)

    def test_fails_when_only_bazel_runs_a_module(self):
        (self.gradle / "core/model/build/test-results/test/TEST-b.ModelTest.xml").unlink()
        code, _, err, _ = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("core/model: only Bazel ran 1 test case(s):", err)

    def test_same_count_with_different_tests_fails(self):
        self.write(
            self.gradle / "core/model/build/test-results/test/TEST-b.ModelTest.xml",
            gradle_xml("b.ModelTest", "another"),
        )
        code, _, err, _ = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("b.ModelTest.`parses a date`", err)
        self.assertIn("b.ModelTest.another", err)

    def test_ignores_the_release_variant_and_other_targets(self):
        self.write(
            self.gradle / "data/articles/build/test-results/testReleaseUnitTest/TEST-a.RepoTest.xml",
            gradle_xml("a.RepoTest", "loads"),
        )
        self.write(self.bazel / "app/instrumentation_tests_apk/test.xml", BAZEL_CORE)
        code, _, err, _ = self.run_main()
        self.assertEqual(code, 0, err)

    def test_fails_without_xml_from_one_build(self):
        for path in self.gradle.rglob("*.xml"):
            path.unlink()
        code, _, err, _ = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("no JUnit XML from Gradle", err)

    def test_module_paths(self):
        self.assertEqual(test_counts.bazel_module(Path("app/tests/test.xml")), "app")
        self.assertEqual(
            test_counts.bazel_module(Path("feature/saved/tests/shard_1_of_3/test.xml")),
            "feature/saved",
        )
        self.assertIsNone(test_counts.bazel_module(Path("app/other/test.xml")))
        self.assertEqual(
            test_counts.gradle_module(Path("app/build/test-results/testDebugUnitTest/TEST-x.xml")),
            "app",
        )
        self.assertIsNone(
            test_counts.gradle_module(Path("app/build/test-results/testReleaseUnitTest/TEST-x.xml"))
        )


if __name__ == "__main__":
    unittest.main()
