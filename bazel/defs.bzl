"""Module macros: the Bazel counterpart of build-logic's convention plugins.

Every module keeps the Gradle source layout (src/main/kotlin, src/test/kotlin, src/main/res,
src/main/AndroidManifest.xml), so Android Studio's Gradle sync and Bazel read the same files.

    kt_jvm_module           androidbuild.kotlin-jvm        pure Kotlin/JVM module
    kt_android_module       androidbuild.android-library   Android library (compose = True for
                            androidbuild.android-compose)  the Compose compiler)
    kt_android_application  app/build.gradle.kts           the APK, its BuildConfig and tests

Each macro defines the module's library as `:<package name>` (so `//core/model` works as a
label), plus `:tests`, one JUnit 4 target (sharded by class count) that runs every *Test.kt class.
Android modules' :tests is an android_local_test: Robolectric tests in it get the module's
resources and merged manifest, and run offline on //bazel/robolectric's framework jar.
"""

load("@bazel_skylib//rules:write_file.bzl", "write_file")
load("@rules_android//android:rules.bzl", "android_binary", "android_local_test")
load("@rules_java//java:defs.bzl", "java_test")
load("@rules_kotlin//kotlin:android.bzl", "kt_android_library")
load("@rules_kotlin//kotlin:jvm.bzl", "kt_jvm_library")

_TEST_SRCS = ["src/test/kotlin/**/*.kt", "src/test/java/**/*.kt"]
_TEST_ROOTS = ["src/test/kotlin/", "src/test/java/"]

_PLUGINS = {
    "compose": "//bazel/kotlin:compose",
    "metro": "//bazel/kotlin:metro",
    "serialization": "//bazel/kotlin:serialization",
}

# The module graph: who may depend on each layer (top-level directory). Bazel enforces it through
# visibility, so `bazel build` fails on a dependency the architecture doesn't allow:
#
#   app        -> anything
#   feature    -> data, client, subsystem, foundation, core
#   data       -> client, subsystem, core
#   client     -> core
#   subsystem  -> foundation, core
#   foundation -> foundation, core
#   core       -> core
_LAYER_VISIBILITY = {
    "client": ["//app:__pkg__", "//data:__subpackages__", "//feature:__subpackages__"],
    "core": ["//visibility:public"],
    "data": ["//app:__pkg__", "//feature:__subpackages__"],
    "feature": ["//app:__pkg__"],
    "foundation": [
        "//app:__pkg__",
        "//feature:__subpackages__",
        "//foundation:__subpackages__",
        "//subsystem:__subpackages__",
    ],
    "subsystem": ["//app:__pkg__", "//data:__subpackages__", "//feature:__subpackages__"],
}

def _layer_visibility():
    layer = native.package_name().split("/")[0]
    if layer not in _LAYER_VISIBILITY:
        fail("%s isn't in a known layer (%s); add it to _LAYER_VISIBILITY in bazel/defs.bzl" % (
            native.package_name(),
            ", ".join(sorted(_LAYER_VISIBILITY)),
        ))
    return _LAYER_VISIBILITY[layer]

def _plugins(names):
    return [_PLUGINS[name] for name in names]

def _module_name():
    return native.package_name().split("/")[-1]

def _test_class(path):
    for root in _TEST_ROOTS:
        if path.startswith(root):
            return path[len(root):-len(".kt")].replace("/", ".")
    fail("unexpected test source: " + path)

# Test classes per shard of a module's test target: a module with more classes runs them in
# parallel JVMs, one with fewer in a single JVM.
_CLASSES_PER_SHARD = 3

# Each test JVM's heap cap, so parallel test shards fit a small CI VM.
_TEST_JVM_FLAGS = ["-Xmx512m"]

# Screenshots under Robolectric's native graphics (@GraphicsMode(NATIVE)) are taken with PixelCopy
# through Robolectric's hardware renderer, as on a device, not a software canvas.
_ROBOLECTRIC_JVM_FLAGS = ["-Drobolectric.pixelCopyRenderMode=hardware"]

# Each module's suite prints this, then its JVM's peak RSS ("VmHWM: <n> kB"), to test.log after its
# last test. ci/test_rss.py looks for the same marker.
_PEAK_RSS_MARKER = "androidbuild.test-jvm-peak-rss"

def _kotlin_name(name):
    """Quotes a package segment or class name for Kotlin source (it may be a keyword)."""
    return ".".join(["`%s`" % part for part in name.split(".")])

def _unit_tests(
        library,
        deps,
        plugins,
        extra_deps = [],
        excludes = [],
        custom_package = None,
        android_test_deps = []):
    """A test library compiled once, and one sharded JUnit target (:tests) for its classes.

    :tests runs every *Test.kt class in the library; run one with --test_filter=<class name>.
    With custom_package (an Android module's namespace), :tests is an android_local_test, so
    Robolectric tests see the library's resources; other tests run on the JVM as before.
    android_test_deps are also the android_local_test's deps, so their resources and manifests
    (e.g. ui-test-manifest's activity for Compose UI tests) merge into the test's.
    """
    srcs = native.glob(_TEST_SRCS, exclude = excludes, allow_empty = True)
    test_classes = [_test_class(src) for src in srcs if src.endswith("Test.kt")]
    if not test_classes:
        native.test_suite(name = "tests", tests = [])
        return

    # A JUnit 4 suite of the module's test classes: one JVM start per shard instead of per class.
    suite_package = "androidbuild.bazeltests." + native.package_name().replace("/", ".")
    write_file(
        name = "test_suite_src",
        out = "test_suite/ModuleTests.kt",
        content = [
            "package " + _kotlin_name(suite_package),
            "",
            "@org.junit.runner.RunWith(org.junit.runners.Suite::class)",
            "@org.junit.runners.Suite.SuiteClasses(",
        ] + ["    %s::class," % _kotlin_name(test_class) for test_class in test_classes] + [
            ")",
            "internal class ModuleTests {",
            "    companion object {",
            "        // This JVM's peak RSS (Linux), which ci/test_rss.py reads from test.log.",
            "        @JvmStatic",
            "        @org.junit.AfterClass",
            "        fun reportPeakRss() {",
            "            val status = java.io.File(\"/proc/self/status\")",
            "            if (!status.exists()) return",
            "            val peak = status.readLines().firstOrNull { it.startsWith(\"VmHWM:\") } ?: return",
            "            System.err.println(\"%s \" + peak)" % _PEAK_RSS_MARKER,
            "        }",
            "    }",
            "}",
        ],
    )
    kt_jvm_library(
        name = "test_lib",
        testonly = True,
        srcs = srcs + [":test_suite_src"],
        resources = native.glob(["src/test/resources/**"], allow_empty = True),
        resource_strip_prefix = native.package_name() + "/src/test/resources",
        associates = [library],
        plugins = plugins,
        deps = deps + extra_deps + [
            "@maven//:junit_junit",
            "@maven//:org_jetbrains_kotlinx_kotlinx_coroutines_test",
        ],
    )
    shards = (len(test_classes) + _CLASSES_PER_SHARD - 1) // _CLASSES_PER_SHARD
    if custom_package:
        android_local_test(
            name = "tests",
            size = "small",
            test_class = suite_package + ".ModuleTests",
            shard_count = shards if shards > 1 else None,
            jvm_flags = _TEST_JVM_FLAGS + _ROBOLECTRIC_JVM_FLAGS,
            # The test's R class (in the module's package) carries the ids of the resource APK
            # Robolectric loads, merged from the library and its dependencies.
            custom_package = custom_package,
            deps = [library] + android_test_deps,
            robolectric_properties_file = "//bazel/robolectric:deps_properties",
            # Screenshot tests' goldens (//bazel/robolectric:roborazzi_compose).
            data = ["//bazel/robolectric:android_all"] + native.glob(
                ["src/test/screenshots/**"],
                allow_empty = True,
            ),
            # First, so tests load the -jvm variants of libraries the APK uses as -android.
            runtime_deps = ["//third_party/jvm_test_variants", ":test_lib"],
        )
        return
    java_test(
        name = "tests",
        size = "small",
        test_class = suite_package + ".ModuleTests",
        shard_count = shards if shards > 1 else None,
        jvm_flags = _TEST_JVM_FLAGS,
        # First, so tests load the -jvm variants of libraries the APK uses as -android.
        runtime_deps = ["//third_party/jvm_test_variants", ":test_lib"],
    )

def kt_jvm_module(
        name = None,
        deps = [],
        exports = [],
        plugins = [],
        test_deps = [],
        visibility = None):
    """A pure Kotlin/JVM module (androidbuild.kotlin-jvm).

    Args:
      name: the library's name; defaults to the package's directory name.
      deps: implementation dependencies.
      exports: api dependencies (also compiled against).
      plugins: compiler plugins by name: "metro", "serialization".
      test_deps: extra testImplementation dependencies.
      visibility: who may depend on the library; defaults to the layer's rule above.
    """
    name = name or _module_name()
    kt_jvm_library(
        name = name,
        srcs = native.glob(["src/main/kotlin/**/*.kt", "src/main/java/**/*.kt"], allow_empty = True),
        resources = native.glob(["src/main/resources/**"], allow_empty = True),
        resource_strip_prefix = native.package_name() + "/src/main/resources",
        plugins = _plugins(plugins),
        exports = exports,
        deps = deps + exports,
        visibility = visibility or _layer_visibility(),
    )
    _unit_tests(":" + name, deps + exports + test_deps, _plugins(plugins))

def kt_android_module(
        custom_package,
        name = None,
        deps = [],
        exports = [],
        plugins = [],
        compose = False,
        test_deps = [],
        visibility = None):
    """An Android library module (androidbuild.android-library / android-compose).

    Args:
      custom_package: the module's namespace (its R class package).
      name: the library's name; defaults to the package's directory name.
      deps: implementation dependencies.
      exports: api dependencies (also compiled against).
      plugins: compiler plugins by name: "metro", "serialization".
      compose: whether the module uses Jetpack Compose (applies the Compose compiler).
      test_deps: extra testImplementation dependencies, also merged into the tests' resources
        and manifest (e.g. //bazel/robolectric:compose_ui_test).
      visibility: who may depend on the library; defaults to the layer's rule above.
    """
    name = name or _module_name()
    plugin_names = plugins + (["compose"] if compose else [])
    resources = native.glob(["src/main/res/**"], allow_empty = True)
    manifest = native.glob(["src/main/AndroidManifest.xml"], allow_empty = True)
    if resources and not manifest:
        native.genrule(
            name = "manifest",
            outs = ["AndroidManifest.xml"],
            cmd = "echo '<manifest package=\"%s\" />' > $@" % custom_package,
        )
        manifest = [":manifest"]
    kt_android_library(
        name = name,
        srcs = native.glob(["src/main/kotlin/**/*.kt", "src/main/java/**/*.kt"], allow_empty = True),
        custom_package = custom_package,
        manifest = manifest[0] if manifest else None,
        # Merge the module's manifest entries (e.g. the widget receivers) into the APK's.
        exports_manifest = 1 if manifest else 0,
        resource_files = resources,
        plugins = _plugins(plugin_names),
        exports = exports,
        deps = deps + exports,
        visibility = visibility or _layer_visibility(),
    )

    # Like Gradle's Android unit tests: JVM tests that compile against android.jar, with the
    # module's resources for those that run on Robolectric.
    _unit_tests(
        ":" + name,
        deps + exports + test_deps,
        _plugins(plugin_names),
        extra_deps = ["//bazel/android:android_jar_for_tests"],
        custom_package = custom_package,
        android_test_deps = test_deps,
    )

def _build_config(name, package, fields):
    """Generates <package>.BuildConfig as a Kotlin object; DEBUG follows --compilation_mode."""

    def lines(debug):
        return ["package " + package, "", "object BuildConfig {"] + [
            "    const val DEBUG: Boolean = " + debug,
        ] + [
            '    const val %s: String = "%s"' % (field, value)
            for field, value in sorted(fields.items())
        ] + ["}", ""]

    write_file(
        name = name,
        out = "BuildConfig.kt",
        content = select({
            "//bazel/config:release": lines("false"),
            "//conditions:default": lines("true"),
        }),
    )

def kt_android_application(
        custom_package,
        application_id,
        version_code,
        version_name,
        min_sdk,
        target_sdk,
        name = "app",
        build_config = {},
        deps = [],
        plugins = [],
        test_deps = [],
        test_excludes = [],
        android_test_deps = [],
        debug_key = None,
        proguard_specs = []):
    """The application module (the app's android_binary, a library for its code, and tests).

    Defines :lib (the app's code and resources), :<name> (the APK), :tests (unit tests) and,
    when src/androidTest exists, :instrumentation_tests_apk (the instrumentation APK).

    Args:
      custom_package: the app's namespace.
      name: the APK target's name.
      application_id: the applicationId.
      version_code: versionCode.
      version_name: versionName (also BuildConfig.VERSION_NAME).
      min_sdk: minSdk.
      target_sdk: targetSdk.
      build_config: extra BuildConfig string fields.
      deps: implementation dependencies.
      plugins: compiler plugins by name ("compose" is always applied).
      test_deps: extra unit test dependencies.
      test_excludes: unit test sources to leave out (globs).
      android_test_deps: instrumentation test dependencies.
      debug_key: keystore that signs debug builds.
      proguard_specs: R8 rules for optimized (-c opt) builds.
    """
    _build_config(
        name = "build_config",
        package = custom_package,
        fields = dict(build_config, VERSION_NAME = version_name),
    )
    plugin_targets = _plugins(plugins + ["compose"])

    # The app's code and resources. Its manifest only declares minSdk (so aapt2 accepts
    # resources like adaptive icons); src/main/AndroidManifest.xml is the APK's manifest.
    write_file(
        name = "lib_manifest",
        out = "lib/AndroidManifest.xml",
        content = [
            '<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="%s">' % custom_package,
            '    <uses-sdk android:minSdkVersion="%d" />' % min_sdk,
            "</manifest>",
        ],
    )
    kt_android_library(
        name = "lib",
        srcs = native.glob(["src/main/kotlin/**/*.kt", "src/main/java/**/*.kt"], allow_empty = True) +
               [":build_config"],
        custom_package = custom_package,
        manifest = ":lib_manifest",
        resource_files = native.glob(["src/main/res/**"]),
        plugins = plugin_targets,
        deps = deps,
        visibility = ["//visibility:private"],
    )
    manifest_values = {
        "applicationId": application_id,
        "minSdkVersion": str(min_sdk),
        "targetSdkVersion": str(target_sdk),
        "versionCode": str(version_code),
        "versionName": version_name,
    }
    android_binary(
        name = name,
        custom_package = custom_package,
        manifest = "src/main/AndroidManifest.xml",
        manifest_values = manifest_values,
        debug_key = debug_key,
        proguard_specs = select({
            "//bazel/config:release": proguard_specs,
            "//conditions:default": [],
        }),
        shrink_resources = select({
            "//bazel/config:release": 1,
            "//conditions:default": 0,
        }),
        deps = [":lib"],
    )
    _unit_tests(
        ":lib",
        deps + test_deps,
        plugin_targets,
        extra_deps = ["//bazel/android:android_jar_for_tests"],
        excludes = test_excludes,
    )

    android_test_srcs = native.glob(["src/androidTest/kotlin/**/*.kt", "src/androidTest/java/**/*.kt"], allow_empty = True)
    if android_test_srcs:
        native.genrule(
            name = "instrumentation_manifest",
            outs = ["androidTest/AndroidManifest.xml"],
            cmd = """cat > $@ <<'EOF'
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="%s.test">
  <uses-sdk android:minSdkVersion="%d" />
  <instrumentation android:name="%s.TestRunner" android:targetPackage="%s" />
</manifest>
EOF""" % (application_id, min_sdk, custom_package, application_id),
        )
        kt_android_library(
            name = "instrumentation_lib",
            testonly = True,
            srcs = android_test_srcs,
            custom_package = custom_package + ".test",
            manifest = ":instrumentation_manifest",
            plugins = plugin_targets,
            deps = [":lib"] + deps + android_test_deps,
            visibility = ["//visibility:private"],
        )
        android_binary(
            name = "instrumentation_tests_apk",
            testonly = True,
            custom_package = custom_package + ".test",
            instruments = ":" + name,
            manifest = ":instrumentation_manifest",
            manifest_values = dict(manifest_values, applicationId = application_id + ".test"),
            debug_key = debug_key,
            deps = [":instrumentation_lib"],
        )
