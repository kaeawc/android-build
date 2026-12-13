"""The instrumented tests CI must run: how many there are, how to shard them, and whether a run
executed them all.

    python3 ci/instrumented_tests.py shards app/src/androidTest
        Prints the emulator.wtf shard count for the @Test methods under the directory (empty when
        one shard is enough, so the action's default applies).

    python3 ci/instrumented_tests.py check app/src/androidTest build/test-results
        Counts the test cases the JUnit XML reports under the results directory executed (not
        skipped) and fails when that is fewer than the @Test methods in the sources. Appends a
        table to $GITHUB_STEP_SUMMARY when it's set.

A test cache hit or a filter that drops tests silently passes a run with fewer tests; this check
fails it instead.
"""

import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

# Test methods per emulator.wtf shard, and the most shards a run asks for.
TESTS_PER_SHARD = 20
MAX_SHARDS = 8

# `@Test` (also `@org.junit.Test`) as an annotation, not `@TestApp` or `@TestParameter`.
_TEST_ANNOTATION = re.compile(r"@(?:org\.junit\.)?Test\b(?![.\w])")
_COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.DOTALL)


def count_test_methods(source_dir):
    """The @Test annotations in the Kotlin and Java sources under source_dir, comments excluded."""
    count = 0
    for path in sorted(Path(source_dir).rglob("*")):
        if path.suffix in (".kt", ".java") and path.is_file():
            source = _COMMENT.sub("", path.read_text(encoding="utf-8"))
            count += len(_TEST_ANNOTATION.findall(source))
    return count


def shard_count(tests):
    """Shards for a run of `tests` test methods: one per TESTS_PER_SHARD, at most MAX_SHARDS."""
    return max(1, min(MAX_SHARDS, -(-tests // TESTS_PER_SHARD)))


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def executed_test_cases(results_dir):
    """(executed, skipped) test cases in the JUnit XML files under results_dir."""
    executed = skipped = 0
    for path in sorted(Path(results_dir).rglob("*.xml")):
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError as error:
            raise SystemExit(f"{path}: not JUnit XML ({error})")
        for case in root.iter():
            if _local(case.tag) != "testcase":
                continue
            if any(_local(child.tag) == "skipped" for child in case):
                skipped += 1
            else:
                executed += 1
    return executed, skipped


def check(source_dir, results_dir, summary_path=None):
    """Returns the exit status: 0 when the run executed at least every @Test method."""
    expected = count_test_methods(source_dir)
    executed, skipped = executed_test_cases(results_dir)
    ok = executed >= expected
    lines = [
        "### Instrumented tests",
        "",
        "| `@Test` methods in sources | Executed | Skipped |",
        "|---|---|---|",
        f"| {expected} | {executed} | {skipped} |",
        "",
    ]
    if not ok:
        lines.append(
            f"**{expected - executed} fewer test(s) ran than `{source_dir}` declares.**"
        )
        lines.append("")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as summary:
            summary.write("\n".join(lines) + "\n")
    print(f"@Test methods: {expected}, executed: {executed}, skipped: {skipped}")
    if not ok:
        print(
            f"::error::{expected - executed} fewer instrumented test(s) ran than "
            f"{source_dir} declares ({executed} of {expected})"
        )
        return 1
    return 0


def main(argv):
    if len(argv) == 2 and argv[0] == "shards":
        shards = shard_count(count_test_methods(argv[1]))
        print(shards if shards > 1 else "")
        return 0
    if len(argv) == 3 and argv[0] == "check":
        return check(argv[1], argv[2], os.environ.get("GITHUB_STEP_SUMMARY"))
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
