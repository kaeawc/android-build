"""Tests for sync_versions.py. Run from the repository root:

    python3 -m unittest discover -s bazel/scripts -p '*_test.py'
"""

import hashlib
import os
import re
import sys
import tomllib
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sync_versions  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]

CATALOG = """
[versions]
build-kotlin = "2.5.0"
build-kotlin-coroutines = "1.11.0"
kotlinx-serialization = "1.13.0"
bazel-asm = "9.11.1"
coil = "3.6.3"
bom = "2026.12.00"
jsoup = "1.24.1"

[libraries]
kgp = { module = "org.jetbrains.kotlin:kotlin-gradle-plugin", version.ref = "build-kotlin" }
coil-compose = { module = "io.coil-kt.coil3:coil-compose", version.ref = "coil" }
compose-bom = { module = "androidx.compose:compose-bom", version.ref = "bom" }
compose-ui = { group = "androidx.compose.ui", name = "ui" }
jsoup = { module = "org.jsoup:jsoup", version.ref = "jsoup" }
zxing = "com.google.zxing:core:3.5.4"
"""


def fake_fetcher(responses):
    calls = []

    def fetch(url):
        calls.append(url)
        if url not in responses:
            raise OSError(f"404 {url}")
        return responses[url]

    return fetch, calls


def kotlin_responses(version):
    responses = {sync_versions.KOTLINC_SHA256_URL.format(v=version): b"ab" * 32 + b"  kotlin-compiler.zip\n"}
    for artifact in sync_versions.BTAPI_ARTIFACTS.values():
        path = f"org/jetbrains/kotlin/{artifact}/{version}/{artifact}-{version}.jar"
        # Only Central serves these: the mirror's 404 must fall through to it.
        responses[f"{sync_versions.MAVEN_MIRRORS[-1]}/{path}"] = artifact.encode()
    return responses


class MavenInputsTest(unittest.TestCase):
    def setUp(self):
        self.artifacts, self.boms = sync_versions.maven_inputs(tomllib.loads(CATALOG))

    def test_gradle_only_libraries_are_left_out(self):
        self.assertFalse(any("kotlin-gradle-plugin" in a for a in self.artifacts))

    def test_multiplatform_roots_become_their_variant(self):
        self.assertIn("io.coil-kt.coil3:coil-compose-android:3.6.3", self.artifacts)
        self.assertNotIn("io.coil-kt.coil3:coil-compose:3.6.3", self.artifacts)

    def test_boms_and_bom_managed_artifacts(self):
        self.assertEqual(self.boms, ["androidx.compose:compose-bom:2026.12.00"])
        self.assertIn("androidx.compose.ui:ui", self.artifacts)

    def test_literal_versions(self):
        self.assertIn("com.google.zxing:core:3.5.4", self.artifacts)

    def test_bazel_only_artifacts_take_catalog_versions(self):
        self.assertIn("org.jetbrains.kotlin:kotlin-stdlib:2.5.0", self.artifacts)
        self.assertIn("org.ow2.asm:asm-tree:9.11.1", self.artifacts)

    def test_sorted(self):
        modules = [":".join(a.split(":")[:2]) for a in self.artifacts]
        self.assertEqual(modules, sorted(modules))

    def test_missing_version_ref_fails(self):
        catalog = tomllib.loads(CATALOG.replace('jsoup = "1.24.1"\n', ""))
        with self.assertRaisesRegex(sync_versions.SyncError, "no version 'jsoup'"):
            sync_versions.maven_inputs(catalog)


class GenerateTest(unittest.TestCase):
    def setUp(self):
        self.catalog = tomllib.loads(CATALOG)
        fetch, _ = fake_fetcher(kotlin_responses("2.5.0"))
        self.generated = sync_versions.generate(self.catalog, "", fetcher=fetch)

    def test_kotlin_bump_downloads_hashes(self):
        self.assertIn('sha256 = "' + "ab" * 32 + '"', self.generated)
        stdlib = hashlib.sha256(b"kotlin-stdlib").hexdigest()
        self.assertIn(f'stdlib_sha256 = "{stdlib}"', self.generated)
        self.assertEqual(sync_versions.current_hashes(self.generated)[0], "2.5.0")

    def test_unchanged_kotlin_reuses_hashes_without_downloading(self):
        fetch, calls = fake_fetcher({})
        again = sync_versions.generate(self.catalog, self.generated, fetcher=fetch, offline=True)
        self.assertEqual(again, self.generated)
        self.assertEqual(calls, [])

    def test_catalog_change_reaches_the_generated_file(self):
        catalog = tomllib.loads(CATALOG.replace('jsoup = "1.24.1"', 'jsoup = "1.25.0"'))
        text = sync_versions.generate(catalog, self.generated, offline=True)
        self.assertIn('"org.jsoup:jsoup:1.25.0"', text)

    def test_kotlin_bump_offline_fails(self):
        catalog = tomllib.loads(CATALOG.replace('build-kotlin = "2.5.0"', 'build-kotlin = "2.5.10"'))
        with self.assertRaisesRegex(sync_versions.SyncError, "2.5.10"):
            sync_versions.generate(catalog, self.generated, offline=True)

    def test_kotlin_bump_rehashes_and_moves_kotlin_artifacts(self):
        catalog = tomllib.loads(CATALOG.replace('build-kotlin = "2.5.0"', 'build-kotlin = "2.5.10"'))
        fetch, calls = fake_fetcher(kotlin_responses("2.5.10"))
        text = sync_versions.generate(catalog, self.generated, fetcher=fetch)
        self.assertEqual(sync_versions.current_hashes(text)[0], "2.5.10")
        self.assertIn('"org.jetbrains.kotlin:kotlin-stdlib:2.5.10"', text)
        self.assertTrue(all("2.5.10" in url for url in calls))

    def test_unreachable_hashes_fail(self):
        catalog = tomllib.loads(CATALOG.replace('build-kotlin = "2.5.0"', 'build-kotlin = "2.5.10"'))
        fetch, _ = fake_fetcher({})
        with self.assertRaisesRegex(sync_versions.SyncError, "couldn't download"):
            sync_versions.generate(catalog, self.generated, fetcher=fetch)


class RepositoryTest(unittest.TestCase):
    """The committed files: the generated file matches the catalog, and MODULE.bazel takes its
    artifacts from it."""

    def setUp(self):
        self.cwd = os.getcwd()
        os.chdir(ROOT)

    def tearDown(self):
        os.chdir(self.cwd)

    def test_generated_file_is_current(self):
        self.assertEqual(sync_versions.main(["--check"]), 0)

    def test_module_bazel_includes_it_before_maven_install(self):
        module = Path("MODULE.bazel").read_text()
        include = module.index('include("//bazel:versions.MODULE.bazel")')
        self.assertLess(include, module.index('maven.install(\n    name = "maven",'))

    def test_module_bazel_declares_no_catalog_version(self):
        module = Path("MODULE.bazel").read_text()
        install = module[module.index('maven.install(\n    name = "maven",') :]
        install = install[: install.index("\n)\n")]
        self.assertIn("artifacts = GRADLE_ALIGNMENT,", install)
        self.assertNotIn("boms", install)
        self.assertIsNone(re.search(r"kotlinc_version|btapi_impl_version", module))


if __name__ == "__main__":
    unittest.main()
