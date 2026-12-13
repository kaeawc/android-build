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
| One test class | `bazel test //data/articles:CacheModelsTest` |
| Everything CI builds | `bazel build //... && bazel test //...` |
| Format and lint BUILD / .bzl / MODULE.bazel | `bazel run //bazel:buildifier` (CI runs `//bazel:buildifier_check`) |

Put machine-specific settings (cache locations, `--jobs`, worker limits) in `user.bazelrc` at the
repository root. It's git-ignored and imported by `.bazelrc`.

## Layout

| Path | What |
|---|---|
| `MODULE.bazel` | Bazel modules, JDK 27, Kotlin 2.5.0, the Android SDK, and Maven artifacts |
| `maven_install.json` | Lock file for `@maven` |
| `bazel/defs.bzl` | Module macros: `kt_jvm_module`, `kt_android_module`, `kt_android_application`, the Bazel counterparts of `build-logic`'s convention plugins |
| `bazel/kotlin/` | Kotlin toolchain (language 2.4, Java 25 bytecode, project-wide opt-ins) and compiler plugins (Compose, kotlinx.serialization, Metro) |
| `bazel/jdk/` | Temurin 27 as `remotejdk_27`, and the Java compile toolchain that runs javac on it |
| `bazel/scripts/repin.py` | Repins `@maven` to the versions Gradle resolves (see below) |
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

Gradle and Bazel pin Kotlin separately, and Dependabot only bumps the Gradle side. For a new
Kotlin release, change all of these in one commit:

1. `gradle/libs.versions.toml`: `build-kotlin` (the Kotlin Gradle plugin, the Compose compiler
   and serialization plugins), and `build-kotlin-language` if the language version moves.
2. `MODULE.bazel`, Kotlin section: `kotlinc_version` (version, and the sha256 of
   `kotlin-compiler-<version>.zip` from the JetBrains/kotlin GitHub release) and
   `btapi_impl_version` (version, and the sha256 of each of its nine jars from
   `repo1.maven.org/maven2/org/jetbrains/kotlin/<artifact>/<version>/`). Download and hash them
   (`shasum -a 256`); bazel-contrib/rules_kotlin's `versions.bzl` lists the same hashes once it
   upgrades.
3. `MODULE.bazel`, `maven.install`: `kotlin-stdlib` and `kotlin-compose-compiler-plugin-embeddable`.
4. `bazel/kotlin/BUILD.bazel`: `language_version` and `api_version`, kept equal to
   `build-kotlin-language`. rules_kotlin only accepts versions it knows (`kotlin/internal/toolchains.bzl`
   at the pinned commit), so a new language version may need a newer `archive_override` commit.
5. Check that the Metro compiler plugin (`metro` in the catalog) supports the release.
6. Run `bazel/scripts/repin.py` (it realigns `kotlin-stdlib-common` and the rest of
   `GRADLE_ALIGNMENT`), then `bazel build //app` and `./gradlew :app:assembleDebug`.

## JDK and bytecode level

- **JDK 27** (Temurin) runs every tool: kotlinc, javac, R8/D8 and the Android resource tools. It's
  hermetic: `MODULE.bazel` downloads it through `//bazel/jdk:extensions.bzl` because rules_java's
  remote JDKs stop at 25.
- **Java 25 bytecode.** rules_android's dexer (R8 9.3) rejects Java 26 class files, so Bazel and
  Gradle (`build-java-target`) both emit Java 25. Kotlin 2.4 itself could go to 26.

## Dependencies

Maven artifacts are listed in `MODULE.bazel` and pinned in `maven_install.json`. The versions
match `gradle/libs.versions.toml`; `repin.py` bumps an artifact `MODULE.bazel` declares older than
Gradle resolves it.

**After changing artifacts, repin** (not plain `bazel run @maven//:pin`; see the alignment note
below). CI's Dependency Versions job runs it with `--check`:

```
bazel/scripts/repin.py
```

**Dependabot.** On a Dependabot pull request that changes `gradle/libs.versions.toml`, the
Dependabot Repin workflow (`.github/workflows/dependabot-repin.yml`) runs `repin.py` and pushes
the result to the branch as a commit GitHub signs, through the `android-build-repin` GitHub App.
Its private key is the Dependabot secret `REPIN_APP_PRIVATE_KEY` (runs Dependabot triggers can't
read Actions secrets). A Kotlin bump still needs the steps in "Bumping Kotlin": `repin.py` stops
on the kotlinc hashes, and the workflow fails until someone pushes them. Once the repin commit is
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
  fails if an artifact listed in `MODULE.bazel` is older than what Gradle resolves, which means
  the two version lists drifted.
- **One variant per library in the APK.** Bazel merges duplicate classes first-wins, without an
  error. `repin.py` redirects `-jvm` variants that Gradle replaces with `-android` ones
  (`GRADLE_VARIANTS`), for example `okhttp-jvm`, which `logging-interceptor` depends on.
  JVM unit tests still need those `-jvm` jars, because the Android variants call Android APIs.
  `//third_party/jvm_test_variants` (`JVM_TEST_VARIANTS`) puts them first on every unit test's
  classpath.
- **Unit tests of Android modules** run on the plain JVM against `android.jar`, like Gradle's
  local unit tests without Robolectric.

## Not covered by Bazel

- **Static analysis** is [Krit](https://github.com/kaeawc/krit) (`ci/validate_krit.sh`), which reads
  the sources directly: no build needed.
- **Android Studio** syncs the Gradle build. The [Bazel plugin for IntelliJ](https://github.com/bazelbuild/intellij)
  can import this workspace too, but isn't set up here.
