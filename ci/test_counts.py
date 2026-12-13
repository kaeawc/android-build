"""Checks that Bazel and Gradle run the same unit tests in every module.

    python3 ci/test_counts.py BAZEL_TESTLOGS GRADLE_ROOT

BAZEL_TESTLOGS holds `bazel test`'s JUnit XML (<package>/tests/test.xml, or
<package>/tests/shard_K_of_N/test.xml for a sharded target). Under GRADLE_ROOT, each module's
build/test-results/test/ (Kotlin/JVM) or build/test-results/testDebugUnitTest/ (Android) holds
Gradle's. The check fails when a module's two sets of test cases differ, and lists the test cases
only one build ran. A test class Bazel's target doesn't pick up, or a test source set Gradle
doesn't compile, would otherwise go unnoticed. Appends a per-module table to
$GITHUB_STEP_SUMMARY when it's set.
"""

import os
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

# Gradle's unit test tasks to count: JVM modules' `test` and Android modules' debug variant
# (testReleaseUnitTest runs the same tests again).
GRADLE_TASKS = ("test", "testDebugUnitTest")

# The most test cases listed per module and build when the two differ.
MAX_LISTED = 20


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def read_cases(path):
    """(classname, name, skipped) for each test case in a JUnit XML file."""
    cases = []
    for element in ET.parse(path).getroot().iter():
        if _local(element.tag) != "testcase":
            continue
        skipped = any(_local(child.tag) == "skipped" for child in element)
        cases.append((element.get("classname", ""), element.get("name", ""), skipped))
    return cases


def bazel_module(relative):
    """The module of a test.xml path relative to bazel-testlogs, or None for another target."""
    parts = relative.parts
    if parts[-1] != "test.xml":
        return None
    parts = parts[:-1]
    if parts and parts[-1].startswith("shard_"):
        parts = parts[:-1]
    if len(parts) < 2 or parts[-1] != "tests":
        return None
    return "/".join(parts[:-1])


def gradle_module(relative):
    """The module of a TEST-*.xml path relative to the Gradle root, or None for another task."""
    parts = relative.parts
    if len(parts) < 5 or not parts[-1].startswith("TEST-") or parts[-1][-4:] != ".xml":
        return None
    if parts[-4:-2] != ("build", "test-results") or parts[-2] not in GRADLE_TASKS:
        return None
    return "/".join(parts[:-4]) or "."


def collect(root, module_of, pattern):
    """{module: Counter of (classname, name)} and {module: skipped count} under root."""
    root = Path(root)
    cases = {}
    skipped = Counter()
    for path in sorted(root.rglob(pattern)):
        module = module_of(path.relative_to(root))
        if module is None:
            continue
        counter = cases.setdefault(module, Counter())
        for classname, name, was_skipped in read_cases(path):
            counter[(classname, name)] += 1
            skipped[module] += was_skipped
    return cases, skipped


def compare(bazel, gradle):
    """[(module, bazel count, gradle count, only in Bazel, only in Gradle)], sorted by module."""
    rows = []
    for module in sorted(set(bazel) | set(gradle)):
        in_bazel = bazel.get(module, Counter())
        in_gradle = gradle.get(module, Counter())
        rows.append(
            (
                module,
                sum(in_bazel.values()),
                sum(in_gradle.values()),
                sorted((in_bazel - in_gradle).elements()),
                sorted((in_gradle - in_bazel).elements()),
            )
        )
    return rows


def _name(case):
    classname, name = case
    return "%s.%s" % (classname, name) if classname else name


def report(rows, bazel_skipped, gradle_skipped):
    """The Markdown summary of the comparison."""
    lines = [
        "### Unit tests: Bazel vs Gradle",
        "",
        "| Module | Bazel | Gradle | |",
        "| --- | ---: | ---: | --- |",
    ]
    for module, bazel_count, gradle_count, only_bazel, only_gradle in rows:
        status = "differs" if only_bazel or only_gradle else "ok"
        lines.append("| `%s` | %d | %d | %s |" % (module, bazel_count, gradle_count, status))
    total_bazel = sum(row[1] for row in rows)
    total_gradle = sum(row[2] for row in rows)
    lines.append("| **Total** | **%d** | **%d** | |" % (total_bazel, total_gradle))
    lines.append("")
    lines.append(
        "Skipped: %d under Bazel, %d under Gradle."
        % (sum(bazel_skipped.values()), sum(gradle_skipped.values()))
    )
    return "\n".join(lines) + "\n"


def _listing(build, module, cases):
    lines = ["%s: only %s ran %d test case(s):" % (module, build, len(cases))]
    lines += ["  " + _name(case) for case in cases[:MAX_LISTED]]
    if len(cases) > MAX_LISTED:
        lines.append("  ... and %d more" % (len(cases) - MAX_LISTED))
    return lines


def main(argv):
    if len(argv) != 3:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    bazel, bazel_skipped = collect(argv[1], bazel_module, "test.xml")
    gradle, gradle_skipped = collect(argv[2], gradle_module, "TEST-*.xml")
    if not bazel or not gradle:
        print(
            "error: no JUnit XML from %s (Bazel: %d modules, Gradle: %d modules)"
            % ("Bazel" if not bazel else "Gradle", len(bazel), len(gradle)),
            file=sys.stderr,
        )
        return 1

    rows = compare(bazel, gradle)
    summary = report(rows, bazel_skipped, gradle_skipped)
    print(summary)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as out:
            out.write(summary)

    problems = []
    for module, _, _, only_bazel, only_gradle in rows:
        if only_bazel:
            problems += _listing("Bazel", module, only_bazel)
        if only_gradle:
            problems += _listing("Gradle", module, only_gradle)
    if problems:
        print("error: Bazel and Gradle ran different unit tests", file=sys.stderr)
        print("\n".join(problems), file=sys.stderr)
        return 1
    print("Bazel and Gradle ran the same %d unit tests." % sum(row[1] for row in rows))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
