"""Tests for repin.py's GRADLE_ALIGNMENT bookkeeping. Run from the repository root:

    python3 -m unittest discover -s bazel/scripts -p '*_test.py'
"""

import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import repin  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]

MODULE = """maven = use_extension("@rules_jvm_external//:extensions.bzl", "maven")

GRADLE_ALIGNMENT = [
    "androidx.collection:collection:1.7.0",  # the Maven resolver picks the nearest version, 1.4.0
    "org.jetbrains:annotations:23.0.0",
]

GRADLE_VARIANTS = {
    "androidx.datastore:datastore-core-jvm": "androidx.datastore:datastore-core-android",
}
"""


def lock(versions):
    return json.dumps({"artifacts": {f"{c}:jar": {"version": v} for c, v in versions.items()}})


class AlignmentTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.cwd = os.getcwd()
        os.chdir(self.dir.name)
        self.addCleanup(os.chdir, self.cwd)
        Path("MODULE.bazel").write_text(MODULE)

    def test_reads_reasons_and_marks_entries_without_one(self):
        pins, reasons = repin.read_pins()
        self.assertEqual(
            pins,
            {"androidx.collection:collection": "1.7.0", "org.jetbrains:annotations": "23.0.0"},
        )
        self.assertEqual(reasons["androidx.collection:collection"], "the Maven resolver picks the nearest version, 1.4.0")
        self.assertEqual(reasons["org.jetbrains:annotations"], "")

    def test_writes_one_reason_per_entry(self):
        pins = {"b.g:b": "2.0", "a.g:a": "1.0"}
        repin.write_pins(pins, {"a.g:a": "reason a", "b.g:b": "reason b"})
        text = Path("MODULE.bazel").read_text()
        self.assertIn('GRADLE_ALIGNMENT = [\n    "a.g:a:1.0",  # reason a\n    "b.g:b:2.0",  # reason b\n]', text)
        self.assertEqual(repin.read_pins(), (pins, {"a.g:a": "reason a", "b.g:b": "reason b"}))

    def test_a_reason_may_quote_a_range(self):
        pins = {"a.g:a": "1.7.0", "b.g:b": "2.0"}
        reasons = {"a.g:a": "strict ranges the Maven resolver can't reconcile: [1.7.0,1.7.0]", "b.g:b": "b"}
        repin.write_pins(pins, reasons)
        repin.write_pins(pins, reasons)
        self.assertEqual(repin.read_pins(), (pins, reasons))
        self.assertIn('    "b.g:b:2.0",  # b\n]\n\nGRADLE_VARIANTS', Path("MODULE.bazel").read_text())

    def test_lagging_pin_names_the_version_the_resolver_picked(self):
        Path("maven_install.json").write_text(
            lock({"androidx.collection:collection": "1.4.0", "androidx.core:core": "1.19.1"})
        )
        pins, reasons = repin.lagging_pins({"androidx.collection:collection": "1.7.0", "androidx.core:core": "1.19.1"})
        self.assertEqual(pins, {"androidx.collection:collection": "1.7.0"})
        self.assertEqual(reasons, {"androidx.collection:collection": "the Maven resolver picks the nearest version, 1.4.0"})

    def test_lagging_pin_for_a_root_older_than_its_android_artifact(self):
        Path("maven_install.json").write_text(
            lock({"androidx.savedstate:savedstate": "1.2.1", "androidx.savedstate:savedstate-android": "1.5.0"})
        )
        pins, reasons = repin.lagging_pins({})
        self.assertEqual(pins, {"androidx.savedstate:savedstate": "1.5.0"})
        self.assertEqual(reasons["androidx.savedstate:savedstate"], "resolved 1.2.1, older than its -android artifact")

    def test_conflict_pins_quote_the_ranges(self):
        pins, reasons = repin.conflict_pins(
            [
                "androidx.compose.ui:ui:aar:1.13.1 -> androidx.collection:collection:jar:[1.7.0,1.7.0]",
                "androidx.core:core:aar:1.19.1 -> androidx.collection:collection:jar:1.4.0",
            ]
        )
        self.assertEqual(
            pins,
            {
                "androidx.collection:collection": "1.7.0",
                "androidx.compose.ui:ui": "1.13.1",
                "androidx.core:core": "1.19.1",
            },
        )
        self.assertEqual(
            reasons["androidx.collection:collection"],
            "strict ranges the Maven resolver can't reconcile: [1.7.0,1.7.0]",
        )
        self.assertEqual(reasons["androidx.compose.ui:ui"], "declares a strict range in that conflict")

    def test_declared_coords_include_bom_managed_artifacts(self):
        generated = Path("versions.MODULE.bazel")
        generated.write_text('artifacts = [\n    "androidx.compose.ui:ui-test-manifest",\n    "junit:junit:4.13.2",\n]\n')
        with mock.patch.object(repin, "GENERATED", generated):
            self.assertEqual(repin.declared_coords(), {"androidx.compose.ui:ui-test-manifest", "junit:junit"})

    def test_variant_targets_missing_from_the_lock_are_pinned(self):
        Path("maven_install.json").write_text(lock({"androidx.datastore:datastore-core-jvm": "1.3.0"}))
        gradle = {"androidx.datastore:datastore-core-android": "1.3.0"}
        self.assertEqual(
            repin.unfetched_variant_pins(gradle, repin.read_variants()),
            {"androidx.datastore:datastore-core-android": "1.3.0"},
        )

    def test_check_fails_on_an_entry_without_a_reason(self):
        Path("maven_install.json").write_text(
            lock({"androidx.collection:collection": "1.7.0", "org.jetbrains:annotations": "23.0.0"})
        )
        with (
            mock.patch.object(repin.sync_versions, "main", return_value=0),
            mock.patch.object(repin, "gradle_versions", return_value={}),
            mock.patch.object(repin, "declared_artifacts", return_value={}),
            mock.patch.object(repin, "sync_jvm_test_variants", return_value=True),
            mock.patch.object(sys, "argv", ["repin.py", "--check"]),
            mock.patch("builtins.print") as printed,
        ):
            self.assertEqual(repin.main(), 1)
        output = "\n".join(str(c.args[0]) for c in printed.call_args_list)
        self.assertIn("org.jetbrains:annotations has no reason", output)
        self.assertNotIn("androidx.collection:collection has no reason", output)


class ModuleTest(unittest.TestCase):
    def test_every_alignment_pin_has_a_reason(self):
        body = repin.LIST_RE.search((ROOT / "MODULE.bazel").read_text()).group(2)
        entries = [line for line in body.splitlines() if line.strip().startswith('"')]
        self.assertTrue(entries)
        unexplained = [line.strip() for line in entries if not re.search(r'",\s+# \S', line)]
        self.assertEqual(unexplained, [])

    def test_no_alignment_pin_redeclares_an_artifact(self):
        pins, _ = repin.read_pins_from((ROOT / "MODULE.bazel").read_text())
        with mock.patch.object(repin, "GENERATED", ROOT / repin.GENERATED):
            self.assertEqual(sorted(set(pins) & repin.declared_coords()), [])

    def test_maven_keeps_the_maven_resolver(self):
        # resolver = "gradle" resolves for a plain JVM project (docs/bazel.md, "Resolver"): it
        # picks -desktop and -jvmstubs variants instead of the -android ones the APK needs.
        module = (ROOT / "MODULE.bazel").read_text()
        install = module[module.index('lock_file = "//:maven_install.json"') :]
        self.assertRegex(install[: install.index("use_repo(")], r'resolver = "maven",')


if __name__ == "__main__":
    unittest.main()
