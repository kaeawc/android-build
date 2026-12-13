#!/usr/bin/env python3
"""Checks that Kotlin incremental compilation produces the same outputs as a clean build.

The persistent Kotlin worker compiles incrementally (.bazelrc), and its flags aren't part of the
action key: an incremental result that differs from a clean one would be cached and shared as if it
were the clean one. This script proves, for a fixed list of edits (bazel/ic-edits/*.toml), that it
doesn't:

1. Two output bases build the same targets. The incremental side ("ic") uses the persistent workers
   as .bazelrc configures them. The reference side reads a copy of .bazelrc without the
   incremental compilation flags (--noworkspace_rc), so its workers compile every action from
   scratch and nothing in it is ever compiled incrementally. Neither
   side reads or writes a disk or remote cache.
2. Warm-up: a comment is added to one source of every Kotlin source set, built, then removed and
   built again. A worker's first compilation of a target is a plain one and its second sets up the
   incremental state, so after the warm-up every edit below compiles incrementally.
3. For each edit: its setup steps (if any) are applied and built on the ic side, then its changes;
   the ic side and the reference side build the edited tree, and their outputs are compared. Then
   the tree is restored, the ic side builds it again, and its outputs are compared with the
   reference build of the unedited tree.

Outputs compared: every jar a KotlinCompile action of the targets writes (class jars and ABI jars),
entry by entry (contents only, so entry timestamps don't count), and the classes*.dex files of the
APKs. Any difference fails the check.

--sandboxed-workers runs the ic side with sandboxed (multiplex) workers (--config=ic-sandboxed).
--self-test proves the comparison catches stale outputs: it applies the self-test edit but builds
only the edited package on the ic side, so its dependents keep outputs compiled against the old
code, and passes only when the check reports a difference.

Usage (from the repository root; takes the better part of an hour from cold):
    bazel/scripts/ic_check.py --report                 all edits, prints the table
    bazel/scripts/ic_check.py --report --sandboxed-workers
    bazel/scripts/ic_check.py --edits body-edit,file-add --targets //app
    bazel/scripts/ic_check.py --self-test
"""

import argparse
import gzip
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

EDITS_DIR = Path("bazel/ic-edits")
DEFAULT_TARGETS = ["//..."]
APKS = ["app/app.apk"]
SELF_TEST_EDIT = "inline-function-body"
WARM_UP_COMMENT = "\n// ic-check warm-up\n"
# A source set: <module>/src/<set>/(kotlin|java)/...
SOURCE_SET_RE = re.compile(r"^(.*?/src/[^/]+)/(?:kotlin|java)/.+\.kt$")
# The worker's --config=ic-summary line: "kotlin incremental compilation: incremental, 2/8 sources
# compiled, backup 59 ms, ...": sources compiled out of the target's sources.
SUMMARY_SOURCES_RE = re.compile(r"(\d+)/(\d+) sources compiled")


@dataclass
class Build:
    seconds: float
    compile_ms: int
    summary: list[str]


@dataclass
class Row:
    edit: str
    sources: str
    compile_ms: int
    build_s: float
    identical: bool
    restored_identical: bool
    differences: list[str] = field(default_factory=list)


def log(message: str) -> None:
    print(f"[ic_check] {message}", file=sys.stderr, flush=True)


# --- Edits -----------------------------------------------------------------------------------


def load_edits(names: list[str] | None) -> list[tuple[str, dict]]:
    edits = []
    for path in sorted(EDITS_DIR.glob("*.toml")):
        with path.open("rb") as f:
            edits.append((path.stem, tomllib.load(f)))
    if names:
        known = {name for name, _ in edits}
        unknown = [name for name in names if name not in known]
        if unknown:
            sys.exit(f"Unknown edits: {', '.join(unknown)} (in {EDITS_DIR}: {', '.join(sorted(known))})")
        edits = [(name, edit) for name, edit in edits if name in names]
    return edits


class Tree:
    """Applies changes to the working tree and restores every touched file afterwards."""

    def __init__(self) -> None:
        self.saved: dict[Path, bytes | None] = {}

    def _save(self, path: Path) -> None:
        if path not in self.saved:
            self.saved[path] = path.read_bytes() if path.exists() else None

    def apply(self, change: dict) -> None:
        path = Path(change["path"])
        self._save(path)
        if "rename_to" in change:
            target = Path(change["rename_to"])
            self._save(target)
            if target.exists():
                raise ValueError(f"{target} exists; can't rename {path} to it")
            target.write_bytes(path.read_bytes())
            path.unlink()
        elif change.get("delete"):
            path.unlink()
        elif "create" in change:
            if path.exists():
                raise ValueError(f"{path} exists; can't create it")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(change["create"])
        elif "append" in change:
            path.write_text(path.read_text() + change["append"])
        elif "old" in change:
            text = path.read_text()
            count = text.count(change["old"])
            if count != 1:
                raise ValueError(f"{path}: expected the edit's old text once, found it {count} times")
            path.write_text(text.replace(change["old"], change["new"]))
        else:
            raise ValueError(f"{path}: a change needs one of rename_to, delete, create, append, old/new")

    def restore(self) -> None:
        for path, content in self.saved.items():
            if content is None:
                if path.exists():
                    path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
        self.saved.clear()


def warm_up_changes() -> list[dict]:
    """One comment appended to the first Kotlin file of every source set."""
    files = subprocess.run(["git", "ls-files", "*.kt"], check=True, capture_output=True, text=True).stdout
    first: dict[str, str] = {}
    for path in sorted(files.splitlines()):
        match = SOURCE_SET_RE.match(path)
        if match and not path.startswith("build-logic/"):
            first.setdefault(match.group(1), path)
    return [{"path": path, "append": WARM_UP_COMMENT} for path in first.values()]


# --- Bazel -----------------------------------------------------------------------------------


class Bazel:
    def __init__(self, name: str, output_base: Path, flags: list[str], workdir: Path, startup: list[str] = ()) -> None:
        self.name = name
        self.startup = list(startup)
        self.output_base = output_base
        self.flags = flags
        self.workdir = workdir
        self.builds = 0

    def _startup(self) -> list[str]:
        return ["bazel", f"--output_base={self.output_base}", *self.startup]

    def build(self, targets: list[str], extra: tuple[str, ...] = ()) -> Build:
        """extra: flags for this build only, ones that don't change action keys or the analysis cache."""
        self.builds += 1
        profile = self.workdir / f"{self.name}-{self.builds}.profile.json"
        flags = [*self.flags, *extra]
        command = [*self._startup(), "build", *flags, f"--profile={profile}", "--noslim_profile", *targets]
        log(f"{self.name}: bazel build {' '.join(flags)} {' '.join(targets)} ({resources(self.workdir)})")
        start = time.monotonic()
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        seconds = time.monotonic() - start
        (self.workdir / f"{self.name}-{self.builds}.log").write_text(result.stdout)
        log(f"{self.name}: {seconds:.0f} s; {resources(self.workdir)}")
        if result.returncode != 0:
            print(result.stdout[-20000:], file=sys.stderr)
            raise RuntimeError(f"{self.name}: bazel build failed ({result.returncode})")
        summary = [line.strip() for line in result.stdout.splitlines() if re.search(r"\bincremental", line, re.I)]
        return Build(seconds, kotlin_compile_ms(profile), summary)

    def execution_root(self) -> Path:
        out = subprocess.run([*self._startup(), "info", *self.flags, "execution_root"], check=True, capture_output=True, text=True)
        return Path(out.stdout.strip())

    def kotlin_outputs(self, targets: list[str]) -> list[str]:
        """Execroot-relative jars the KotlinCompile actions of the targets write."""
        query = f"mnemonic('KotlinCompile', deps(set({' '.join(targets)})))"
        out = subprocess.run(
            [*self._startup(), "aquery", *self.flags, "--output=jsonproto", "--include_commandline=false", query],
            check=True,
            capture_output=True,
            text=True,
        )
        graph = json.loads(out.stdout or "{}")
        fragments = {f["id"]: f for f in graph.get("pathFragments", [])}

        def path(fragment_id: int) -> str:
            parts = []
            while fragment_id:
                fragment = fragments[fragment_id]
                parts.append(fragment["label"])
                fragment_id = fragment.get("parentId", 0)
            return "/".join(reversed(parts))

        artifacts = {a["id"]: path(a["pathFragmentId"]) for a in graph.get("artifacts", [])}
        jars = {artifacts[o] for action in graph.get("actions", []) for o in action.get("outputIds", [])}
        return sorted(j for j in jars if j.endswith(".jar"))

    def shutdown(self) -> None:
        if shutil.which("bazel"):
            subprocess.run([*self._startup(), "shutdown"], check=False)


def resources(path: Path) -> str:
    """Free disk and memory, so a runner that runs out of either says which."""
    free = shutil.disk_usage(path).free / 2**30
    memory = "?"
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                memory = f"{int(line.split()[1]) / 2**20:.1f}"
    except OSError:
        pass
    return f"{free:.1f} GiB disk free, {memory} GiB memory available"


def reference_bazelrc(workdir: Path) -> Path:
    """.bazelrc without the lines that make the Kotlin worker compile incrementally."""
    lines = Path(".bazelrc").read_text().splitlines(keepends=True)
    kept = [line for line in lines if "experimental_incremental_compilation" not in line]
    if len(kept) == len(lines):
        raise RuntimeError(".bazelrc has no incremental compilation flag to leave out of the reference side")
    workspace = str(Path.cwd())
    rc = workdir / "reference.bazelrc"
    rc.write_text("".join(kept).replace("%workspace%", workspace))
    return rc


def kotlin_compile_ms(profile: Path) -> int:
    """Wall time of the KotlinCompile actions in a Bazel JSON profile."""
    try:
        opener = gzip.open if profile.suffix == ".gz" else open
        with opener(profile, "rt") as f:
            trace = json.load(f)
    except (OSError, ValueError):
        return -1
    events = trace.get("traceEvents", trace) if isinstance(trace, dict) else trace
    total = 0
    for event in events:
        if event.get("ph") != "X" or event.get("cat") != "action processing":
            continue
        args = event.get("args") or {}
        if args.get("mnemonic") == "KotlinCompile" or (not args.get("mnemonic") and "Kotlin" in event.get("name", "")):
            total += int(event.get("dur", 0))
    return total // 1000


# --- Comparison ------------------------------------------------------------------------------


def entries(path: Path, only_dex: bool = False) -> dict[str, str]:
    """sha256 of every file entry of a zip (contents only: timestamps and order don't count)."""
    result = {}
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            if info.is_dir() or (only_dex and not re.fullmatch(r"classes\d*\.dex", info.filename)):
                continue
            result[info.filename] = hashlib.sha256(archive.read(info)).hexdigest()
    return result


def snapshot(root: Path, jars: list[str]) -> dict[str, dict[str, str] | None]:
    shot: dict[str, dict[str, str] | None] = {}
    for jar in jars:
        path = root / jar
        shot[jar] = entries(path) if path.exists() else None
    for apk in APKS:
        matches = sorted((root / "bazel-out").glob(f"*/bin/{apk}"))
        for path in matches:
            shot[str(path.relative_to(root))] = entries(path, only_dex=True)
    return shot


def compare(ic: dict, reference: dict) -> list[str]:
    differences = []
    for output in sorted(set(ic) | set(reference)):
        a, b = ic.get(output), reference.get(output)
        if a is None and b is None:
            continue
        if a is None or b is None:
            differences.append(f"{output}: only built by the {'reference' if a is None else 'ic'} side")
            continue
        changed = sorted(name for name in set(a) | set(b) if a.get(name) != b.get(name))
        if changed:
            shown = ", ".join(changed[:5]) + (f" and {len(changed) - 5} more" if len(changed) > 5 else "")
            differences.append(f"{output}: {shown}")
    return differences


# --- Run -------------------------------------------------------------------------------------


def sources_recompiled(summary: list[str]) -> str:
    """Sources compiled / sources of the compiled targets, summed over the build's compilations."""
    counts = [(int(m.group(1)), int(m.group(2))) for line in summary for m in [SUMMARY_SOURCES_RE.search(line)] if m]
    if not counts:
        return "?" if summary else "0"
    compiled, total = sum(c for c, _ in counts), sum(t for _, t in counts)
    return f"{compiled}/{total} ({len(counts)} compilations)"


def run(args: argparse.Namespace) -> int:
    edits = load_edits([SELF_TEST_EDIT] if args.self_test else args.edits)
    workdir = Path(args.workdir or tempfile.mkdtemp(prefix="ic_check."))
    workdir.mkdir(parents=True, exist_ok=True)
    # One worker per mnemonic (Javac, Aapt2, dexing...; KotlinCompile is one multiplex worker): with
    # the default four, the incremental side's idle workers alone left 3 GB of a 16 GB GitHub
    # runner for the reference build, and the runner died.
    base_flags = [
        "--disk_cache=",
        "--noremote_accept_cached",
        "--noremote_upload_local_results",
        "--worker_max_instances=1",
        *args.bazel_flag,
    ]
    ic_flags = [*base_flags, "--config=ic-summary"] + (["--config=ic-sandboxed"] if args.sandboxed_workers else [])
    ic = Bazel("ic", workdir / "ic-output-base", ic_flags, workdir)
    strategy = [] if args.reference_strategy == "worker" else [f"--strategy=KotlinCompile={args.reference_strategy}"]
    reference = Bazel(
        "reference",
        workdir / "reference-output-base",
        [*base_flags, *strategy],
        workdir,
        startup=["--noworkspace_rc", f"--bazelrc={reference_bazelrc(workdir)}"],
    )
    targets = args.targets
    tree = Tree()
    rows: list[Row] = []
    try:
        log(f"logs and output bases in {workdir}")
        # The reference side's cold build first, and its server stopped after every build: its
        # workers keep no incremental state, so stopping them loses only memory. Two servers with
        # their workers idle next to a cold build exhaust a 16 GB GitHub runner.
        reference.build(targets)
        reference_root = reference.execution_root()
        reference.shutdown()
        ic.build(targets)
        jars = ic.kotlin_outputs(targets)
        log(f"comparing {len(jars)} Kotlin jars and the APKs' dex files")
        ic_root = ic.execution_root()
        clean = snapshot(reference_root, jars)
        differences = compare(snapshot(ic_root, jars), clean)
        if differences:
            log("the two sides differ before any edit: " + "; ".join(differences[:10]))
            return 1

        if not args.no_warm_up:
            for change in warm_up_changes():
                tree.apply(change)
            ic.build(targets)
            tree.restore()
            ic.build(targets)

        for name, edit in edits:
            log(f"edit {name}: {edit.get('description', '')}")
            for change in edit.get("setup", []):
                tree.apply(change)
            if edit.get("setup"):
                ic.build(targets)
            for change in edit["change"]:
                tree.apply(change)
            ic_targets = [edit["self_test_target"]] if args.self_test else targets
            built = ic.build(ic_targets)
            # Two jobs: this build runs beside the ic server and its idle workers. Unlimited, it
            # left 2.5 GiB of a 16 GB runner on the Linux job, and the sandboxed-workers job's
            # runner lost contact late in its run, most likely out of memory.
            reference.build(targets, extra=("--jobs=2",))
            reference.shutdown()
            jars_now = sorted(set(jars) | set(ic.kotlin_outputs(targets)))
            differences = compare(snapshot(ic_root, jars_now), snapshot(reference_root, jars_now))
            tree.restore()
            ic.build(targets)
            restored = compare(snapshot(ic_root, jars), clean)
            for line in built.summary:
                log(f"  {line}")
            rows.append(
                Row(name, sources_recompiled(built.summary), built.compile_ms, built.seconds, not differences, not restored, differences + [f"restored: {d}" for d in restored])
            )
    finally:
        tree.restore()
        if not args.keep_servers:
            ic.shutdown()
            reference.shutdown()

    print_report(rows, args)
    if args.self_test:
        caught = any(not row.identical for row in rows)
        log("self-test " + ("passed: the stale outputs were reported" if caught else "FAILED: stale outputs went unreported"))
        return 0 if caught else 1
    return 0 if all(row.identical and row.restored_identical for row in rows) else 1


def print_report(rows: list[Row], args: argparse.Namespace) -> None:
    mode = "sandboxed multiplex workers" if args.sandboxed_workers else "multiplex workers, not sandboxed"
    lines = [
        f"Kotlin incremental compilation check ({mode}; {' '.join(args.targets)})",
        "",
        "| Edit | Sources recompiled | Kotlin compile (ms) | Build (s) | Outputs identical | Identical after restore |",
        "|---|---:|---:|---:|---|---|",
    ]
    for row in rows:
        lines.append(
            f"| {row.edit} | {row.sources} | {row.compile_ms} | {row.build_s:.1f} | "
            f"{'yes' if row.identical else 'NO'} | {'yes' if row.restored_identical else 'NO'} |"
        )
    differences = [(row.edit, d) for row in rows for d in row.differences]
    if differences:
        lines += ["", "Differences:"] + [f"- {edit}: {d}" for edit, d in differences]
    text = "\n".join(lines)
    if args.report:
        print(text)
    if args.report_file:
        Path(args.report_file).write_text(text + "\n")
    if not args.report and not args.report_file:
        print(text if differences else f"{len(rows)} edits: incremental outputs match the clean build.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--report", action="store_true", help="print the results table")
    parser.add_argument("--report-file", help="also write the table to this file (Markdown)")
    parser.add_argument("--edits", type=lambda s: s.split(","), help="comma-separated edit names (default: all)")
    parser.add_argument("--targets", nargs="+", default=DEFAULT_TARGETS)
    parser.add_argument("--sandboxed-workers", action="store_true", help="ic side with --config=ic-sandboxed")
    parser.add_argument("--self-test", action="store_true", help="prove stale dependents are reported")
    parser.add_argument("--no-warm-up", action="store_true", help="skip the warm-up builds")
    parser.add_argument("--reference-strategy", default="worker", help="KotlinCompile strategy of the reference side (worker: without incremental compilation)")
    parser.add_argument("--bazel-flag", action="append", default=[], help="extra flag for every build (repeatable)")
    parser.add_argument("--workdir", help="output bases, logs and profiles (default: a new temporary directory)")
    parser.add_argument("--keep-servers", action="store_true", help="leave both Bazel servers running")
    args = parser.parse_args()
    if not EDITS_DIR.is_dir():
        sys.exit("Run from the repository root.")
    if not shutil.which("bazel"):
        sys.exit("bazel isn't on PATH (install Bazelisk as bazel).")
    try:
        return run(args)
    except (RuntimeError, ValueError, subprocess.CalledProcessError) as error:
        log(f"error: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
