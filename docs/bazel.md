# Bazel build

Bazel builds, tests and packages every module and the app, on the command line and in CI
([`commit.yml`](../.github/workflows/commit.yml)). The Gradle build stays for Android Studio, which
syncs Gradle projects. Both builds read the same sources (the Gradle
`src/main/kotlin`, `src/test/kotlin`, `src/main/res` layout).

## Requirements

- [Bazelisk](https://github.com/bazelbuild/bazelisk) installed as `bazel`. It reads `.bazelversion` (Bazel 9.3.3).
- An Android SDK in `$ANDROID_HOME` with `platforms;android-37.2` and `build-tools;37.0.0`.
- No JDK: Bazel downloads Temurin 27 itself (`//bazel/jdk`).

## Commands

| What | Command |
|---|---|
| Debug APK | `bazel build //app` → `bazel-bin/app/app.apk` |
| Release APK (R8, resource shrinking, `BuildConfig.DEBUG = false`) | `bazel build -c opt //app` |
| Install on a device | `bazel mobile-install //app` or `adb install bazel-bin/app/app.apk` |
| Instrumentation test APK | `bazel build //app:instrumentation_tests_apk` |
| All unit tests | `bazel test //...` |
| One module's tests | `bazel test //data/articles:tests` |
| One test class | `bazel test //data/articles:tests --test_filter=CacheModelsTest` |
| Coverage (lcov) | `bazel coverage //...` → `bazel-out/_coverage/_coverage_report.dat` |
| Everything CI builds | `bazel build //... && bazel test //...` |
| Format and lint BUILD / .bzl / MODULE.bazel | `bazel run //bazel:buildifier` (CI runs `//bazel:buildifier_check`) |

Put machine-specific settings (cache locations, `--jobs`, worker limits) in `user.bazelrc` at the
repository root. It's git-ignored and imported by `.bazelrc`.

## Layout

| Path | What |
|---|---|
| `MODULE.bazel` | Bazel modules, JDK 27, the Kotlin toolchain, the Android SDK, and `@maven`'s settings |
| `bazel/versions.MODULE.bazel` | Generated from `gradle/libs.versions.toml`: Maven artifacts and BOMs, kotlinc and the Build Tools API with their sha256s |
| `maven_install.json` | Lock file for `@maven` |
| `bazel/defs.bzl` | Module macros: `kt_jvm_module`, `kt_android_module`, `kt_android_application`, the Bazel counterparts of `build-logic`'s convention plugins |
| `bazel/kotlin/` | Kotlin toolchain (language 2.4, Java 25 bytecode, project-wide opt-ins) and compiler plugins (Compose, kotlinx.serialization, Metro) |
| `bazel/jdk/` | Temurin 27 as `remotejdk_27`, and the Java compile toolchain that runs javac on it |
| `bazel/scripts/repin.py` | Repins `@maven` to the versions Gradle resolves (see below) |
| `bazel/scripts/sync_versions.py` | Generates `bazel/versions.MODULE.bazel` from the catalog; `repin.py` runs it first |
| `bazel/robolectric/` | Points Robolectric at its pinned Android framework jar, so Android modules' tests run offline |
| `third_party/okhttp/` | OkHttp for every target: its Android variant (see below) |
| `<module>/BUILD.bazel` | One per module: its dependencies and compiler plugins |

A module's `BUILD.bazel` mirrors its `build.gradle.kts`. For example:

```starlark
load("//bazel:defs.bzl", "kt_android_module")

kt_android_module(
    custom_package = "dev.jasonpearson.android.feature.photography",  # android.namespace
    compose = True,                                                  # androidbuild.android-compose
    plugins = ["metro"],                                             # alias(libs.plugins.metro)
    deps = [                                                         # implementation(...)
        "//data/photography",
        "@maven//:dev_chrisbanes_haze_haze_android",
    ],
)
```

`api(...)` dependencies go in `exports`, `testImplementation(...)` ones in `test_deps`. The library
target is named after the directory (`//feature/photography`), and `:tests` runs every `*Test.kt`.

## Module graph

Each top-level directory is a layer, and `bazel/defs.bzl` gives every module its layer's
visibility, so Bazel's analysis rejects a dependency the architecture doesn't allow (for example
`//feature/saved` depending on `//feature/articles`). This replaces the Gradle module graph
assertion plugin; CI's Module Graph Check runs `bazel build --nobuild //...`. A new top-level
directory needs an entry in `_LAYER_VISIBILITY`.

## Kotlin incremental compilation

Kotlin compiles in persistent workers through the Kotlin Build Tools API, and the workers compile
incrementally: after an edit, a target recompiles only the affected sources instead of all of
them. `.bazelrc` turns this on:

```
build --@rules_kotlin//kotlin/settings:experimental_build_tools_api=true
build --worker_extra_flag=KotlinCompile=--experimental_incremental_compilation
```

The first compilation of a target is a plain one. Its next compilation sets up the incremental
state, and every compilation after that is incremental. To see what each compilation did, build
with `--config=ic-summary`:

```
bazel build --config=ic-summary //feature/photography
```

Worker flags aren't part of action keys, so incremental and clean builds share disk and remote
cache entries. CI's builds compile each target once, so they never create incremental state.

### Checking incremental compilation

Because incremental and clean results share cache entries, an incremental compilation must
produce exactly what a clean one does. `bazel/scripts/ic_check.py` checks that for a fixed list of
edits in `bazel/ic-edits/` (one TOML file each): a body edit, a private function added, a public
signature change, an `internal` change, an inline function body, a `@Composable` body, a field
added to a `@Serializable` class, a Metro `@Provides` body, a file added, deleted and renamed, a
class moved between files, and a resource-only edit.

It builds the targets in two output bases: one compiles Kotlin in the persistent workers as
`.bazelrc` sets them up, the other with a copy of `.bazelrc` without the incremental compilation
flags, so its workers compile every action from scratch. (`--reference-strategy=sandboxed` compiles
the reference side without workers instead: one JVM per action, too slow and memory-hungry for
`//...` on a GitHub runner.) Neither uses a disk or remote cache. After a warm-up that gives every
target incremental state, it applies each edit, builds both sides and compares every Kotlin jar
(entry contents, not timestamps) and the APK's `classes*.dex`, then restores the tree and compares
again. Any difference fails.

```
bazel/scripts/ic_check.py --report                     # all edits, prints a table
bazel/scripts/ic_check.py --report --sandboxed-workers # with --config=ic-sandboxed
bazel/scripts/ic_check.py --edits body-edit --targets //app
bazel/scripts/ic_check.py --self-test                  # a stale build must be reported
```

The table lists, per edit, the sources recompiled (from `--config=ic-summary`), the Kotlin compile
time (`KotlinCompile` actions in the build's profile), the build time, and whether the outputs
matched. A run of all edits takes the better part of an hour from cold. The IC Check workflow
(`.github/workflows/ic-check.yml`) runs it weekly, by hand, and on pull requests that change
`MODULE.bazel`, `.bazelrc`, `bazel/kotlin/` or the check itself, on Linux (with and without
sandboxed workers) and macOS arm64.

`--config=ic-sandboxed` (`--worker_sandboxing`, `--experimental_worker_multiplex_sandboxing`)
keeps a worker from reading inputs its action didn't declare. `--experimental_worker_strict_flagfiles`
isn't in it: Bazel's own Javac worker actions pass a flagfile before their last argument, which it
rejects. It isn't the default yet: it moves into `build` once the check passes with it and its cost
on a one-line edit is measured (#489).

No rules_kotlin release compiles incrementally yet. 2.5.0 has the Build Tools API compilation and
the per-source jdeps ([#1799](https://github.com/bazel-contrib/rules_kotlin/pull/1799)) it needs, but
not the worker's incremental compilation, which is
[0xLucasMarcal/rules_kotlin#1](https://github.com/0xLucasMarcal/rules_kotlin/pull/1): one commit on
bazel-contrib/rules_kotlin master of 2026-12-01. `MODULE.bazel` builds rules_kotlin from that
commit with `archive_override`. The 2.5.0 release can't take it as a patch: it ships the worker
prebuilt (`rules_kotlin.jar`). As soon as upstream merges its incremental compilation
([bazel-contrib/rules_kotlin#1586](https://github.com/bazel-contrib/rules_kotlin/pull/1586)),
`_RULES_KOTLIN_COMMIT` moves to that merge commit on bazel-contrib/rules_kotlin, without waiting
for a release; once a release includes it, the `archive_override` goes (#477). Kotlin language 2.5
waits for the same move: the pinned commit's toolchain accepts language versions up to 2.4.

### Bumping Kotlin

`build-kotlin` in `gradle/libs.versions.toml` is the only Kotlin version. `bazel/scripts/sync_versions.py`
(run by `repin.py`) moves kotlinc, the Build Tools API implementation, `kotlin-stdlib` and the
Compose compiler plugin to it, and downloads the hashes Bazel checks: `kotlin-compiler-<version>.zip.sha256`
from the JetBrains/kotlin GitHub release, and each of the nine Build Tools API jars, from Maven
Central's Cloud Storage mirror (then Central), to hash. Dependabot groups the Kotlin plugins in
one PR, and the Dependabot Repin workflow runs `repin.py` on it, so a patch release needs no manual
commit.

By hand, or for a language version change:

1. `gradle/libs.versions.toml`: `build-kotlin`, and `build-kotlin-language` if the language
   version moves.
2. `bazel/kotlin/BUILD.bazel`: `language_version` and `api_version`, kept equal to
   `build-kotlin-language`. rules_kotlin only accepts versions it knows (`kotlin/internal/toolchains.bzl`
   at the pinned commit), so a new language version may need a newer `archive_override` commit.
3. Check that the Metro compiler plugin (`metro` in the catalog) supports the release.
4. Run `bazel/scripts/repin.py` (it regenerates `bazel/versions.MODULE.bazel` and realigns
   `kotlin-stdlib-common` and the rest of `GRADLE_ALIGNMENT`), then `bazel build //app` and
   `./gradlew :app:assembleDebug`.

## JDK and bytecode level

- **JDK 27** (Temurin) runs every tool: kotlinc, javac, R8/D8 and the Android resource tools. It's
  hermetic: `MODULE.bazel` downloads it through `//bazel/jdk:extensions.bzl` because rules_java's
  remote JDKs stop at 25.
- **Java 25 bytecode.** rules_android's dexer (R8 9.3) rejects Java 26 class files, so Bazel and
  Gradle (`build-java-target`) both emit Java 25. Kotlin 2.4 itself could go to 26.

## Dependencies

Versions live in `gradle/libs.versions.toml` only. `bazel/scripts/sync_versions.py` turns its
`[libraries]` into `@maven`'s artifacts and BOMs in `bazel/versions.MODULE.bazel`, which
`MODULE.bazel` includes; `maven_install.json` pins them. Adding a library is one line in the
catalog and one in a `BUILD.bazel`. The script's tables cover the exceptions: `GRADLE_ONLY`
(build-logic's plugins, desugaring), `BAZEL_VARIANTS` (multiplatform roots Bazel takes as their
`-android`/`-jvm` artifact) and `BAZEL_ONLY` (artifacts Gradle gets from its plugins, at a catalog
version, such as `bazel-asm`). CI's Dependency Versions job fails when the generated file is stale.

**After changing artifacts, repin** (not plain `bazel run @maven//:pin`; see the alignment note
below). CI's Dependency Versions job runs it with `--check`:

```
bazel/scripts/repin.py
```

**Dependabot.** On a Dependabot pull request that changes `gradle/libs.versions.toml`, the
Dependabot Repin workflow (`.github/workflows/dependabot-repin.yml`) runs `repin.py` and pushes
the result to the branch as a commit GitHub signs, through the `android-build-repin` GitHub App.
Its private key is the Dependabot secret `REPIN_APP_PRIVATE_KEY` (runs Dependabot triggers can't
read Actions secrets). Kotlin bumps go through it too (see "Bumping Kotlin"). Once the repin commit is
on a branch, Dependabot stops rebasing that PR itself: when another bump lands first and the lock
files conflict, comment `@dependabot recreate`, and the workflow repins the fresh branch.

Notes on how dependencies resolve differently from Gradle:

- **Kotlin Multiplatform libraries.** Gradle picks each library's Android or JVM variant from
  Gradle module metadata. Bazel resolves plain POMs, so libraries whose root artifact holds only
  common metadata are listed by variant: `coil-compose-android`, `haze-android`,
  `metro:runtime-jvm`, `kotlinx-datetime-jvm`. AndroidX and most kotlinx roots already depend on
  the right variant.
- **OkHttp** publishes `okhttp-jvm` and `okhttp-android` with one API. Modules compile against
  `okhttp-android` (`//third_party/okhttp`), and unit tests run on `okhttp-jvm` (see below).
- **Versions come from Gradle.** rules_jvm_external's Maven resolver resolves a transitive
  conflict to the *nearest* version, not the highest as Gradle does. It can't reconcile AndroidX's
  exact-version ranges (`[1.7.0,1.7.0]`), and it doesn't fetch the `-android` variants that some
  multiplatform roots only reference through Gradle module metadata. Each of those breaks the app
  at runtime (for example, an old `androidx.collection` crashed Compose with
  `ClassNotFoundException`). `repin.py` runs Gradle's dependency report for the app and pins
  every artifact Bazel would resolve differently in `GRADLE_ALIGNMENT` in `MODULE.bazel`. It
  fails if a declared artifact is older than what Gradle resolves (a `BAZEL_ONLY` artifact's
  catalog version lags).
- **Why not `resolver = "gradle"`.** rules_jvm_external 7.2 has a Gradle resolver, which reads
  Gradle module metadata. It was tried for #490 (empty `GRADLE_ALIGNMENT` and `GRADLE_VARIANTS`,
  `version_conflict_policy = "pinned"`). It resolves a plain `apply plugin: 'java'` project's
  `runtimeClasspath`, and has no setting for Android consumer attributes. So it picked the desktop
  and stub variants of every multiplatform library: 36 `-desktop`, 21 `-jvmstubs` and
  `skiko-awt`, against 9 `-android` artifacts, none of which can go in an APK. It also resolved
  some versions older than Gradle does for the app (`androidx.tracing` 1.2.0 against 2.0.5,
  `profileinstaller` 1.4.0 against 1.4.1, `kotlinx-datetime` 0.7.1 against 0.8.0), so
  `GRADLE_ALIGNMENT` would not shrink. `@maven` stays on `resolver = "maven"`. The trial also
  needs `--tool_java_runtime_version=remotejdk_25`: the resolver runs its embedded Gradle 9.5 on
  the tool JDK, and Gradle 9.5 rejects JDK 27 class files.
- **One variant per library in the APK.** Bazel merges duplicate classes first-wins, without an
  error. `repin.py` redirects `-jvm` variants that Gradle replaces with `-android` ones
  (`GRADLE_VARIANTS`), for example `okhttp-jvm`, which `logging-interceptor` depends on.
  JVM unit tests still need those `-jvm` jars, because the Android variants call Android APIs.
  `//third_party/jvm_test_variants` (`JVM_TEST_VARIANTS`) puts them first on every unit test's
  classpath.
- **Unit tests of Android modules** are an `android_local_test` (rules_android), like Gradle's
  local unit tests with `isIncludeAndroidResources`. Tests compile against `android.jar` and run
  on the JVM. A test class with `@RunWith(RobolectricTestRunner::class)` runs on Robolectric with
  the module's resources and merged manifest, so `R.string.*` and `@Config(qualifiers = ...)` work
  (`feature/widget`'s `WidgetResourcesTest`). Robolectric runs offline: its Android framework jar
  (`android-all-instrumented`, ~250 MB) is an `http_file` in `MODULE.bazel` pinned by sha256, and
  `//bazel/robolectric` maps it in `robolectric-deps.properties`. A module that adds Robolectric
  tests puts `//bazel/robolectric` in `test_deps` (`libs.robolectric` in Gradle)
  and `sdk=37` in `src/test/resources/robolectric.properties`. Its native runtime
  (`nativeruntime-dist-compat`, 165 MB) is an `http_jar` too, kept out of `@maven`: pinning
  downloads every artifact from Maven Central, which throttles files this size. When Robolectric
  is bumped, update both jars' versions and sha256s: `android-all-instrumented` to what the new
  release's `DefaultSdkProvider` maps SDK 37 to, the native runtime to what
  `org.robolectric:nativeruntime` depends on.

## Lock files

`maven_install.json` and `maven_jvm_test_variants_install.json` pin every Maven artifact with its
sha256 (`fail_if_repin_required`). `MODULE.bazel.lock` pins the module graph: CI runs with
`--lockfile_mode=error` (`--config=ci`), so commit the lock file a local `bazel` command updates
after a `bazel_dep` change.

## Coverage

`bazel coverage //...` runs every module's tests with JaCoCo (rules_kotlin instruments Kotlin
classes) and merges the results into one lcov report, `bazel-out/_coverage/_coverage_report.dat`.
`.bazelrc`'s `coverage` lines instrument module code only (`--instrumentation_filter`), not test
libraries or third-party jars, and build only the tests. `core/common` isn't instrumented: its tests
call the module's own `inline fun`s, and kotlinc can't inline from a JaCoCo-instrumented class (see
`.bazelrc`). Other modules inline those functions from the uninstrumented ABI jar, so the inlined
lines count toward the calling module. To read it as HTML:
`genhtml bazel-out/_coverage/_coverage_report.dat -o /tmp/coverage`.

CI's Coverage job uploads the report (the `coverage-lcov` artifact) and runs
[`ci/coverage_floor.py`](../ci/coverage_floor.py), which fails when line coverage is below
[`ci/coverage-floor.txt`](../ci/coverage-floor.txt), when the report has no Kotlin line data (a
broken coverage setup), or when a pull request lowers the floor: it only rises. The job summary
shows coverage per module, and the log says when coverage is a point or more above the floor, so
raise it in the same pull request.

Known gap: `feature/about`, `articles`, `photography`, `projects`, `talks` and `settings` (Compose
modules with Metro) are listed in the report with no line data, so their lines count neither way.
The other Compose modules (`foundation/designsystem`, `feature/widget`, `feature/saved`) are
attributed.

## Test resources

Each module's tests run with a 512 MB heap (`-Xmx512m`, `_TEST_JVM_FLAGS` in `bazel/defs.bzl`),
and each test reserves 1 GB of Bazel's local memory budget (`--default_test_resources` in
`.bazelrc`). Bazel schedules tests by memory as well as cores, so a small VM runs only as many test
JVMs at once as fit: 2 on a 4 GB machine. After its last test, each module's suite prints its JVM's
peak RSS to `test.log` (Linux). CI's Unit Tests job lists the largest in the job summary and fails
when one is over 1 GB ([`ci/test_rss.py`](../ci/test_rss.py)). To read them locally after
`bazel test //...`: `python3 ci/test_rss.py bazel-testlogs`.

## Same tests as Gradle

Android Studio runs the unit tests through Gradle, so both builds must run the same ones. Bazel's
`:tests` target picks up each module's `*Test.kt` classes (`bazel/defs.bzl`), Gradle every class in
the test source set. CI's Gradle Unit Tests job runs `./gradlew testDebugUnitTest`, and Unit Test
Counts compares its JUnit XML with Bazel's through [`ci/test_counts.py`](../ci/test_counts.py). It
fails when a module's test cases differ and lists the ones only one build ran. Android modules'
tests (`android_local_test`) run in another configuration than `bazel-testlogs` points to, so CI
first copies every `bazel-out/<configuration>/testlogs` into one tree. To run it locally after both
test runs:

```
mkdir -p testlogs
for logs in bazel-out/*/testlogs; do (cd "$logs" && find . -name test.xml -exec cp --parents {} "$OLDPWD/testlogs/" \;); done
python3 ci/test_counts.py testlogs .
```

## Mirrors

`bazel/downloader.cfg` (`--downloader_config` in `.bazelrc`) fetches Maven Central artifacts from
Google's Cloud Storage mirror of Central first, then Central. The other hosts have no public mirror:
`maven.google.com` / `dl.google.com` (AndroidX), GitHub release archives (rules_kotlin, kotlinc,
protoc) and the Temurin JDK. Every download is checked against a pinned sha256, so any mirror
must serve the same bytes.

To fetch everything through a company Artifactory or Nexus, write a downloader config and point
`user.bazelrc` at it (`common --downloader_config=/path/to/company.cfg`). It replaces
`bazel/downloader.cfg`, so it lists every host:

```
rewrite repo1\.maven\.org/maven2/(.*) artifactory.example.com/maven-central/$1
rewrite maven\.google\.com/(.*) artifactory.example.com/google-maven/$1
rewrite dl\.google\.com/dl/android/maven2/(.*) artifactory.example.com/google-maven/$1
rewrite github\.com/(.*) artifactory.example.com/github/$1
block *
allow artifactory.example.com
```

To check that a fetch needs no Central at all, copy `bazel/downloader.cfg`, add `block repo1.maven.org`,
and run `bazel fetch --downloader_config=<copy> --repository_cache=<empty dir> //...`.

`maven.install`'s resolver (`bazel run @maven//:pin`) reads `repositories` in `MODULE.bazel`, not
the downloader config: repin against a mirror by changing those URLs locally.

## Blocked module bumps

Dependabot bumps `bazel_dep`s weekly. These are held back (`ignore` in `.github/dependabot.yml`)
until the blocker is fixed:

| Module | Held at | Blocked by | Tracking |
|---|---|---|---|
| `rules_java` 10.x | 9.9.0 | rules_jvm_external 7.2 still loads `compatibility_proxy`, which rules_java 10.0.0 removed | #479 |

## Not covered by Bazel

- **Static analysis** is [Krit](https://github.com/kaeawc/krit) (`ci/validate_krit.sh`), which reads
  the sources directly: no build needed.
- **Android Studio** syncs the Gradle build. The [Bazel plugin for IntelliJ](https://github.com/bazelbuild/intellij)
  can import this workspace too, but isn't set up here.
