#!/usr/bin/env python3
"""Generates bazel/versions.MODULE.bazel from gradle/libs.versions.toml.

The version catalog is the one place versions are written (Dependabot reads it). This script
derives Bazel's side from it: the Maven artifacts and BOMs @maven resolves, and the Kotlin
compiler release with the sha256 of kotlinc and of the Build Tools API jars the Kotlin worker
compiles with. MODULE.bazel includes the generated file, so adding a library is one line in the
catalog (plus its BUILD dependency), and a Kotlin bump needs no hand-computed hashes.

Hashes are reused from the current generated file while the Kotlin version is unchanged, so only
a Kotlin bump downloads anything: kotlin-compiler-<version>.zip.sha256 from the JetBrains/kotlin
GitHub release, and each Build Tools API jar (from Maven Central's Cloud Storage mirror, then
Central) to hash it.

bazel/scripts/repin.py runs this first. CI runs it with --check, which never downloads and
fails when the generated file is stale.

Usage (from the repository root):
    bazel/scripts/sync_versions.py           regenerate bazel/versions.MODULE.bazel
    bazel/scripts/sync_versions.py --check   exit 1 if it's stale
"""

import argparse
import hashlib
import re
import sys
import tomllib
import urllib.request
from pathlib import Path

CATALOG = Path("gradle/libs.versions.toml")
GENERATED = Path("bazel/versions.MODULE.bazel")

KOTLIN_VERSION_KEY = "build-kotlin"

# Catalog libraries only the Gradle build uses (build-logic's plugins, core library desugaring,
# which rules_android does itself).
GRADLE_ONLY = {
    "com.android.tools.build:gradle",
    "com.android.tools:desugar_jdk_libs",
    "org.jetbrains.kotlin:compose-compiler-gradle-plugin",
    "org.jetbrains.kotlin:kotlin-gradle-plugin",
}

# Catalog modules Bazel takes as another artifact. Gradle picks a multiplatform library's Android
# or JVM variant from Gradle module metadata; Bazel's resolver reads POMs, and these roots hold
# only common metadata. okhttp: every target uses okhttp-android (//third_party/okhttp).
BAZEL_VARIANTS = {
    "com.squareup.okhttp3:okhttp": "com.squareup.okhttp3:okhttp-android",
    "dev.chrisbanes.haze:haze": "dev.chrisbanes.haze:haze-android",
    "dev.chrisbanes.haze:haze-blur": "dev.chrisbanes.haze:haze-blur-android",
    "dev.chrisbanes.haze:haze-blur-materials": "dev.chrisbanes.haze:haze-blur-materials-android",
    "dev.zacsweers.metro:runtime": "dev.zacsweers.metro:runtime-jvm",
    "io.coil-kt.coil3:coil-compose": "io.coil-kt.coil3:coil-compose-android",
    "io.coil-kt.coil3:coil-network-okhttp": "io.coil-kt.coil3:coil-network-okhttp-android",
    "io.coil-kt.coil3:coil-svg": "io.coil-kt.coil3:coil-svg-android",
    "io.github.takahirom.roborazzi:roborazzi-core": "io.github.takahirom.roborazzi:roborazzi-core-android",
    # The root POM has no -jvm dependency (Gradle module metadata only).
    "org.jetbrains.kotlinx:kotlinx-datetime": "org.jetbrains.kotlinx:kotlinx-datetime-jvm",
}

# Artifacts Bazel needs that the catalog doesn't list as libraries (Gradle gets them from its
# plugins or transitively), each at a catalog version.
BAZEL_ONLY = {
    # The Compose compiler plugin rules_kotlin loads (Gradle's Compose plugin adds it itself).
    "org.jetbrains.kotlin:kotlin-compose-compiler-plugin-embeddable": KOTLIN_VERSION_KEY,
    "org.jetbrains.kotlin:kotlin-stdlib": KOTLIN_VERSION_KEY,
    "org.jetbrains.kotlinx:kotlinx-coroutines-android": "build-kotlin-coroutines",
    "org.jetbrains.kotlinx:kotlinx-serialization-core": "kotlinx-serialization",
    # roborazzi-compose's POM names roborazzi-painter's multiplatform root, which holds only common
    # metadata: Gradle picks this variant from module metadata.
    "io.github.takahirom.roborazzi:roborazzi-painter-jvm": "test-roborazzi",
    # A newer ASM for rules_android's desugarer (MODULE.bazel overrides its ASM with these).
    "org.ow2.asm:asm": "bazel-asm",
    "org.ow2.asm:asm-analysis": "bazel-asm",
    "org.ow2.asm:asm-commons": "bazel-asm",
    "org.ow2.asm:asm-tree": "bazel-asm",
    "org.ow2.asm:asm-util": "bazel-asm",
}

# btapi_impl_version attribute -> the org.jetbrains.kotlin artifact whose jar it hashes.
BTAPI_ARTIFACTS = {
    "annotation_processing_sha256": "kotlin-annotation-processing-embeddable",
    "build_tools_impl_sha256": "kotlin-build-tools-impl",
    "compiler_sha256": "kotlin-compiler-embeddable",
    "daemon_client_sha256": "kotlin-daemon-client",
    "jvm_abi_gen_sha256": "jvm-abi-gen",
    "reflect_sha256": "kotlin-reflect",
    "script_runtime_sha256": "kotlin-script-runtime",
    "stdlib_sha256": "kotlin-stdlib",
    "tooling_core_sha256": "kotlin-tooling-core",
}
KOTLINC_SHA256 = "kotlinc_sha256"

MAVEN_MIRRORS = [
    "https://maven-central.storage-download.googleapis.com/maven2",
    "https://repo1.maven.org/maven2",
]
KOTLINC_SHA256_URL = "https://github.com/JetBrains/kotlin/releases/download/v{v}/kotlin-compiler-{v}.zip.sha256"
SHA256_RE = re.compile(r"\b([0-9a-f]{64})\b")
TIMEOUT_SECONDS = 120


class SyncError(Exception):
    pass


def library_coordinates(name, entry):
    """(group:artifact, version ref or None, literal version or None) of a [libraries] entry."""
    if isinstance(entry, str):
        group, artifact, version = entry.split(":")
        return f"{group}:{artifact}", None, version
    module = entry.get("module") or f"{entry['group']}:{entry['name']}"
    version = entry.get("version")
    if isinstance(version, dict):
        return module, version.get("ref"), version.get("strictly") or version.get("require")
    return module, entry.get("version.ref"), version


def resolve_version(versions, ref, literal, what):
    if ref is not None:
        if ref not in versions:
            raise SyncError(f"{what}: no version '{ref}' in {CATALOG}")
        value = versions[ref]
        return value if isinstance(value, str) else value.get("strictly") or value.get("require")
    return literal


def maven_inputs(catalog):
    """(artifacts, boms) for @maven: sorted 'group:artifact[:version]' lists."""
    versions = catalog.get("versions", {})
    artifacts, boms = {}, []
    for name, entry in catalog.get("libraries", {}).items():
        module, ref, literal = library_coordinates(name, entry)
        if module in GRADLE_ONLY:
            continue
        version = resolve_version(versions, ref, literal, f"library '{name}'")
        if module.endswith("-bom"):
            if not version:
                raise SyncError(f"library '{name}': a BOM needs a version")
            boms.append(f"{module}:{version}")
            continue
        artifacts[BAZEL_VARIANTS.get(module, module)] = version
    for module, ref in BAZEL_ONLY.items():
        if module in artifacts:
            raise SyncError(f"{module} is in {CATALOG}; remove it from BAZEL_ONLY in {Path(__file__).name}")
        artifacts[module] = resolve_version(versions, ref, None, module)
    listed = [f"{m}:{v}" if v else m for m, v in sorted(artifacts.items())]
    return listed, sorted(boms)


def kotlin_version(catalog):
    version = catalog.get("versions", {}).get(KOTLIN_VERSION_KEY)
    if not version:
        raise SyncError(f"no '{KOTLIN_VERSION_KEY}' version in {CATALOG}")
    return version


def current_hashes(text):
    """(kotlin version, {attribute: sha256}) recorded in a generated file, or (None, {})."""
    version = re.search(r'kotlinc_version\(.*?version = "([^"]+)"', text, re.S)
    kotlinc = re.search(r'kotlinc_version\(.*?sha256 = "([0-9a-f]{64})"', text, re.S)
    btapi = re.search(r"btapi_impl_version\((.*?)\n\)", text, re.S)
    if not (version and kotlinc and btapi):
        return None, {}
    hashes = dict(re.findall(r'(\w+_sha256) = "([0-9a-f]{64})"', btapi.group(1)))
    hashes[KOTLINC_SHA256] = kotlinc.group(1)
    if set(hashes) != set(BTAPI_ARTIFACTS) | {KOTLINC_SHA256}:
        return None, {}
    return version.group(1), hashes


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "sync_versions.py"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return response.read()


def jar_sha256(artifact, version, fetcher=fetch):
    path = f"org/jetbrains/kotlin/{artifact}/{version}/{artifact}-{version}.jar"
    errors = []
    for mirror in MAVEN_MIRRORS:
        try:
            return hashlib.sha256(fetcher(f"{mirror}/{path}")).hexdigest()
        except Exception as error:  # noqa: BLE001 - try the next mirror, report all at the end
            errors.append(f"{mirror}: {error}")
    raise SyncError(f"couldn't download {path}: " + "; ".join(errors))


def download_hashes(version, fetcher=fetch):
    print(f"Hashing kotlinc and the Build Tools API jars for Kotlin {version}")
    url = KOTLINC_SHA256_URL.format(v=version)
    try:
        match = SHA256_RE.search(fetcher(url).decode("utf-8", "replace"))
    except Exception as error:  # noqa: BLE001
        raise SyncError(f"couldn't download {url}: {error}") from error
    if not match:
        raise SyncError(f"{url} has no sha256")
    hashes = {KOTLINC_SHA256: match.group(1)}
    for attribute, artifact in BTAPI_ARTIFACTS.items():
        hashes[attribute] = jar_sha256(artifact, version, fetcher)
    return hashes


def string_list(items, indent):
    pad = " " * indent
    return "".join(f'{pad}"{item}",\n' for item in items)


def render(artifacts, boms, version, hashes):
    btapi = "".join(f'    {a} = "{hashes[a]}",\n' for a in sorted(BTAPI_ARTIFACTS))
    return f'''"""Generated by bazel/scripts/sync_versions.py from gradle/libs.versions.toml. Do not edit.

Change versions in the catalog, then run bazel/scripts/repin.py (it runs sync_versions.py first).
MODULE.bazel includes this file before its own maven.install, which sets @maven's other
attributes.
"""

_rules_kotlin_extensions = use_extension(
    "@rules_kotlin//src/main/starlark/core/repositories:bzlmod_setup.bzl",
    "rules_kotlin_extensions",
)
_rules_kotlin_extensions.kotlinc_version(
    sha256 = "{hashes[KOTLINC_SHA256]}",
    version = "{version}",
)

# The Build Tools API implementation the worker compiles (and compiles incrementally) with.
# Named btapi_impl, it replaces the release the rules bundle.
_rules_kotlin_extensions.btapi_impl_version(
    name = "btapi_impl",
{btapi}    version = "{version}",
)

_maven = use_extension("@rules_jvm_external//:extensions.bzl", "maven")
_maven.install(
    name = "maven",
    artifacts = [
{string_list(artifacts, 8)}    ],
    boms = [
{string_list(boms, 8)}    ],
)
'''


def generate(catalog, current_text, fetcher=fetch, offline=False):
    """The generated file's text. Downloads hashes only when the Kotlin version changed, unless
    offline, where a changed version raises SyncError."""
    artifacts, boms = maven_inputs(catalog)
    version = kotlin_version(catalog)
    recorded_version, hashes = current_hashes(current_text)
    if recorded_version != version:
        if offline:
            raise SyncError(
                f"Kotlin is {version} in {CATALOG} but {recorded_version} in {GENERATED}: "
                "run bazel/scripts/sync_versions.py"
            )
        hashes = download_hashes(version, fetcher)
    return render(artifacts, boms, version, hashes)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="exit 1 if the generated file is stale; never downloads")
    args = parser.parse_args(argv)

    catalog = tomllib.loads(CATALOG.read_text())
    current = GENERATED.read_text() if GENERATED.exists() else ""
    try:
        text = generate(catalog, current, offline=args.check)
    except SyncError as error:
        print(error, file=sys.stderr)
        return 1
    if text == current:
        return 0
    if args.check:
        print(f"{GENERATED} is stale: run bazel/scripts/sync_versions.py", file=sys.stderr)
        return 1
    GENERATED.write_text(text)
    print(f"Updated {GENERATED}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
