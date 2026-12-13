"""The Android NDK as @androidndk, read from $ANDROID_NDK_HOME.

rules_android_ndk's own extension fails every build, Kotlin/JVM-only ones included, when
$ANDROID_NDK_HOME is unset: MODULE.bazel registers @androidndk//:all, so every build that
resolves a toolchain fetches the repository. This extension defines the same repository when
the variable is set and an empty one (no toolchains) when it isn't, so only builds that compile
C++ for Android need the NDK. Those fail with "No matching toolchains found" for
@bazel_tools//tools/cpp:toolchain_type and an Android platform: set $ANDROID_NDK_HOME.

CI installs the NDK version pinned in .github/actions/bazel-setup/action.yml.
"""

load("@rules_android_ndk//:rules.bzl", "android_ndk_repository")

def _no_ndk_impl(repository_ctx):
    repository_ctx.file("BUILD.bazel", "# $ANDROID_NDK_HOME is unset: no NDK toolchains (see //bazel/ndk:extensions.bzl).\n")

_no_ndk_repository = repository_rule(implementation = _no_ndk_impl)

def _android_ndk_impl(module_ctx):
    api_level = None
    for module in module_ctx.modules:
        if module.is_root:
            for configure in module.tags.configure:
                api_level = configure.api_level

    # getenv records the variable, so setting or unsetting it re-runs the extension.
    if module_ctx.getenv("ANDROID_NDK_HOME"):
        android_ndk_repository(name = "androidndk", api_level = api_level)
    else:
        _no_ndk_repository(name = "androidndk")

    # Kept out of MODULE.bazel.lock: the result depends on the machine's NDK path.
    return module_ctx.extension_metadata(reproducible = True)

android_ndk = module_extension(
    implementation = _android_ndk_impl,
    tag_classes = {
        "configure": tag_class(attrs = {
            "api_level": attr.int(doc = "The API level native code compiles against: the app's minSdk."),
        }),
    },
)
