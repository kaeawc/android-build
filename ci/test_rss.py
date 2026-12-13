"""Checks each Bazel unit test JVM's peak RSS against a ceiling.

    python3 ci/test_rss.py BAZEL_TESTLOGS [--max-mib N]

Each module's test suite (bazel/defs.bzl) prints its JVM's peak RSS to test.log after its last
test, on Linux: "androidbuild.test-jvm-peak-rss VmHWM: <n> kB". This reads those lines from
BAZEL_TESTLOGS/<package>/tests/test.log (or .../tests/shard_K_of_N/test.log for a sharded target)
and fails when a JVM peaked above the ceiling (1024 MiB by default), when a test log has no such
line, or when there are no test logs. Appends a table, largest first, to $GITHUB_STEP_SUMMARY
when it's set.
"""

import argparse
import os
import re
import sys
from pathlib import Path

# The same marker as _PEAK_RSS_MARKER in bazel/defs.bzl.
MARKER = "androidbuild.test-jvm-peak-rss"
PEAK_RE = re.compile(re.escape(MARKER) + r" VmHWM:\s*(\d+) kB")

# The rows the summary lists: the largest JVMs.
MAX_ROWS = 15


def target_of(relative):
    """The test target (shard included) of a test.log path relative to the test logs root, or None."""
    parts = relative.parts
    if parts[-1] != "test.log":
        return None
    parts = parts[:-1]
    shard = None
    if parts and parts[-1].startswith("shard_"):
        shard = parts[-1]
        parts = parts[:-1]
    if len(parts) < 2 or parts[-1] != "tests":
        return None
    target = "//%s:tests" % "/".join(parts[:-1])
    return "%s (%s)" % (target, shard) if shard else target


def peak_kib(text):
    """The largest peak RSS (kB) the log reports, or None when it reports none."""
    values = [int(value) for value in PEAK_RE.findall(text)]
    return max(values) if values else None


def collect(root):
    """[(target, peak kB or None)] for every module test log under root, sorted by target."""
    root = Path(root)
    rows = []
    for path in sorted(root.rglob("test.log")):
        target = target_of(path.relative_to(root))
        if target is None:
            continue
        rows.append((target, peak_kib(path.read_text(encoding="utf-8", errors="replace"))))
    return rows


def report(rows, max_mib):
    """The Markdown summary: the largest JVMs first."""
    measured = sorted((row for row in rows if row[1] is not None), key=lambda row: -row[1])
    lines = [
        "### Unit test JVM peak RSS (ceiling %d MiB)" % max_mib,
        "",
        "| Test target | Peak RSS (MiB) |",
        "| --- | ---: |",
    ]
    for target, kib in measured[:MAX_ROWS]:
        lines.append("| `%s` | %d |" % (target, round(kib / 1024)))
    if len(measured) > MAX_ROWS:
        lines.append("| ... and %d more | |" % (len(measured) - MAX_ROWS))
    lines.append("")
    lines.append("%d test JVMs measured." % len(measured))
    return "\n".join(lines) + "\n"


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("testlogs")
    parser.add_argument("--max-mib", type=int, default=1024)
    args = parser.parse_args(argv[1:])

    rows = collect(args.testlogs)
    if not rows:
        print("error: no module test logs under %s" % args.testlogs, file=sys.stderr)
        return 1

    summary = report(rows, args.max_mib)
    print(summary)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as out:
            out.write(summary)

    problems = []
    for target, kib in rows:
        if kib is None:
            problems.append("%s: test.log has no peak RSS line (%s)" % (target, MARKER))
        elif kib > args.max_mib * 1024:
            problems.append(
                "%s: peak RSS %d MiB is over %d MiB" % (target, round(kib / 1024), args.max_mib)
            )
    if problems:
        print("error: unit test JVM peak RSS check failed", file=sys.stderr)
        print("\n".join(problems), file=sys.stderr)
        return 1
    print("Every unit test JVM peaked at or under %d MiB." % args.max_mib)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
