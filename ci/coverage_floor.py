"""Line coverage of the modules' Kotlin sources, checked against a floor that only rises.

    python3 ci/coverage_floor.py check <lcov report> ci/coverage-floor.txt [--base-floor <file>]
        Reads the combined lcov report `bazel coverage //...` writes
        (bazel-out/_coverage/_coverage_report.dat) and fails when its line coverage is below the
        floor, or when the report instruments no Kotlin source (a broken coverage setup would
        otherwise pass with an empty report). With --base-floor (the base branch's floor file),
        it also fails when the floor is lower than the base branch's: the floor only rises.
        Appends a per-module table to $GITHUB_STEP_SUMMARY when it's set.

The floor file holds one percentage (e.g. `41.5`); lines starting with `#` are comments.
"""

import os
import sys
from collections import defaultdict

# Coverage this far above the floor gets a reminder to raise it.
RAISE_MARGIN = 1.0


def parse_lcov(text):
    """Maps each source file to {line: hit count} from an lcov report's SF / DA records.

    A file that appears in several records (one per test target, in an unmerged report) keeps the
    highest hit count of each line, so a line counts once however many tests ran it.
    """
    files = defaultdict(dict)
    source = None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("SF:"):
            source = line[3:]
            files[source]
        elif line.startswith("DA:") and source is not None:
            fields = line[3:].split(",")
            number, hits = int(fields[0]), int(fields[1])
            lines = files[source]
            lines[number] = max(lines.get(number, 0), hits)
        elif line == "end_of_record":
            source = None
    return dict(files)


def module_of(path):
    """The module a source path belongs to: the directories before src/ (e.g. `data/articles`)."""
    parts = path.split("/")
    if "src" in parts:
        return "/".join(parts[: parts.index("src")]) or "(root)"
    return "/".join(parts[:-1]) or "(root)"


def summarize(files):
    """(covered, total) lines per module, and overall under the key None."""
    totals = defaultdict(lambda: [0, 0])
    for path, lines in files.items():
        covered = sum(1 for hits in lines.values() if hits > 0)
        for key in (module_of(path), None):
            totals[key][0] += covered
            totals[key][1] += len(lines)
    return {key: tuple(value) for key, value in totals.items()}


def percent(covered, total):
    return 100.0 * covered / total if total else 0.0


def read_floor(path):
    """The percentage in a floor file, ignoring blank and `#` lines."""
    with open(path, encoding="utf-8") as f:
        values = [line.strip() for line in f if line.strip() and not line.lstrip().startswith("#")]
    if len(values) != 1:
        raise ValueError(f"{path}: expected one percentage, found {len(values)} values")
    value = float(values[0])
    if not 0.0 <= value <= 100.0:
        raise ValueError(f"{path}: {value} isn't a percentage")
    return value


def summary_table(totals, floor):
    rows = [
        "| Module | Lines | Covered | Line coverage |",
        "|---|---:|---:|---:|",
    ]
    for module in sorted(key for key in totals if key is not None):
        covered, total = totals[module]
        rows.append(f"| `{module}` | {total} | {covered} | {percent(covered, total):.1f}% |")
    covered, total = totals.get(None, (0, 0))
    rows.append(f"| **All** | {total} | {covered} | **{percent(covered, total):.1f}%** |")
    return "\n".join(["### Coverage", "", f"Floor: {floor:.1f}%", ""] + rows) + "\n"


def check(report_path, floor_path, base_floor_path=None, summary_path=None, out=sys.stdout):
    """Returns the problems found (empty when the check passes) and prints the result."""
    with open(report_path, encoding="utf-8") as f:
        files = parse_lcov(f.read())
    floor = read_floor(floor_path)
    totals = summarize(files)
    covered, total = totals.get(None, (0, 0))
    coverage = percent(covered, total)

    problems = []
    if not any(path.endswith(".kt") for path, lines in files.items() if lines):
        problems.append(f"{report_path} has no line data for a Kotlin source: nothing was instrumented")
    elif coverage < floor:
        problems.append(f"line coverage {coverage:.2f}% is below the floor of {floor:.1f}% ({floor_path})")
    if base_floor_path is not None and os.path.exists(base_floor_path):
        base_floor = read_floor(base_floor_path)
        if floor < base_floor:
            problems.append(
                f"{floor_path} lowers the floor from {base_floor:.1f}% to {floor:.1f}%: the floor only rises"
            )

    print(f"Line coverage: {covered}/{total} lines, {coverage:.2f}% (floor {floor:.1f}%)", file=out)
    if not problems and coverage >= floor + RAISE_MARGIN:
        print(f"Coverage is {coverage - floor:.1f} points above the floor: raise {floor_path}", file=out)

    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as f:
            f.write(summary_table(totals, floor))
    return problems


def main(argv):
    args = argv[1:]
    base_floor = None
    if "--base-floor" in args:
        index = args.index("--base-floor")
        if index + 1 >= len(args):
            print(__doc__, file=sys.stderr)
            return 2
        base_floor = args[index + 1]
        del args[index : index + 2]
    if len(args) != 3 or args[0] != "check":
        print(__doc__, file=sys.stderr)
        return 2
    try:
        problems = check(args[1], args[2], base_floor, os.environ.get("GITHUB_STEP_SUMMARY"))
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    for problem in problems:
        print(f"error: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
