"""Native (C/C++) libraries for the APK.

    android_jni_library    a JNI library: libNAME.so in every ABI of the APK, stripped, with
                           the unstripped copy kept for crash symbolication
    native_debug_symbols   the unstripped libraries of every ABI in --android_platforms

android_binary links the static C++ libraries it reaches into one lib<binary name>.so; a shared
library reached through CcInfo is packaged as is. android_jni_library uses the second path, so
the library keeps its own name (System.loadLibrary("NAME")) in the app and its tests.
"""

load("@bazel_skylib//rules:write_file.bzl", "write_file")
load("@rules_android//android:rules.bzl", "android_library")
load("@rules_cc//cc:action_names.bzl", "ACTION_NAMES")
load("@rules_cc//cc:cc_binary.bzl", "cc_binary")
load("@rules_cc//cc:cc_library.bzl", "cc_library")
load("@rules_cc//cc:find_cc_toolchain.bzl", "find_cc_toolchain", "use_cc_toolchain")
load("@rules_cc//cc/common:cc_common.bzl", "cc_common")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")

_ANDROID = ["@platforms//os:android"]

# 16 KB ELF segment alignment, required on devices with 16 KB pages (targetSdk 35+ on Google
# Play). NDK r28+ links this way by default; the flag keeps it explicit. The APK side (16 KB
# zip alignment of the uncompressed .so files) is rules_android's zipalign -P 16.
PAGE_SIZE_LINKOPTS = ["-Wl,-z,max-page-size=16384"]

NativeDebugSymbolsInfo = provider(
    doc = "The unstripped shared library behind a stripped_shared_library.",
    fields = {"library": "File: the unstripped .so"},
)

def _stripped_shared_library_impl(ctx):
    cc_toolchain = find_cc_toolchain(ctx)
    feature_configuration = cc_common.configure_features(
        ctx = ctx,
        cc_toolchain = cc_toolchain,
        requested_features = ctx.features,
        unsupported_features = ctx.disabled_features,
    )
    unstripped = ctx.file.src

    # Same basename: the APK's lib/<abi>/ entry is named after the file.
    stripped = ctx.actions.declare_file("%s_stripped/%s" % (ctx.label.name, unstripped.basename))
    ctx.actions.run(
        executable = cc_common.get_tool_for_action(
            feature_configuration = feature_configuration,
            action_name = ACTION_NAMES.strip,
        ),
        arguments = ["--strip-unneeded", "-o", stripped.path, unstripped.path],
        inputs = depset([unstripped], transitive = [cc_toolchain.all_files]),
        outputs = [stripped],
        mnemonic = "StripSharedLibrary",
        progress_message = "Stripping %{input}",
    )
    library = cc_common.create_library_to_link(
        actions = ctx.actions,
        feature_configuration = feature_configuration,
        cc_toolchain = cc_toolchain,
        dynamic_library = stripped,
    )
    return [
        DefaultInfo(files = depset([stripped])),
        CcInfo(linking_context = cc_common.create_linking_context(
            linker_inputs = depset([cc_common.create_linker_input(
                owner = ctx.label,
                libraries = depset([library]),
            )]),
        )),
        NativeDebugSymbolsInfo(library = unstripped),
        OutputGroupInfo(native_debug_symbols = depset([unstripped])),
    ]

stripped_shared_library = rule(
    implementation = _stripped_shared_library_impl,
    doc = "Strips a shared library (cc_binary with linkshared) and provides it as CcInfo.",
    attrs = {
        "src": attr.label(allow_single_file = [".so"], mandatory = True),
    },
    fragments = ["cpp"],
    toolchains = use_cc_toolchain(),
)

def android_jni_library(name, lib_name, custom_package, srcs, hdrs = [], deps = [], copts = [], linkopts = [], **kwargs):
    """A JNI library packaged as lib<lib_name>.so in each ABI of the APK.

    Defines:
      :<name>              an android_library carrying the library: put it in a Kotlin module's
                           exports (or deps) and the APK packages it
      :<name>_so           the stripped library (CcInfo); native_debug_symbols takes these
      :lib<lib_name>.so    the unstripped library

    The C++ targets are Android-only (target_compatible_with), so `bazel build //...` skips them
    for the host, and :<name> carries the library only in Android configurations (the APK's ABIs):
    JVM unit tests and host builds compile the Kotlin side without it, or the NDK.

    Args:
      name: the android_library's name.
      lib_name: the library name, as passed to System.loadLibrary.
      custom_package: a package name for the android_library's (empty) manifest.
      srcs: C/C++ sources.
      hdrs: headers.
      deps: cc_library dependencies.
      copts: extra compiler flags.
      linkopts: extra linker flags.
      **kwargs: visibility, tags and other common attributes for :<name>.
    """
    so = "lib%s.so" % lib_name
    cc_library(
        name = name + "_objs",
        srcs = srcs,
        hdrs = hdrs,
        # Only the JNIEXPORT functions are exported from the .so.
        copts = ["-fvisibility=hidden"] + copts,
        target_compatible_with = _ANDROID,
        visibility = ["//visibility:private"],
        deps = deps,
        alwayslink = True,
    )
    cc_binary(
        name = so,
        linkshared = True,
        linkopts = PAGE_SIZE_LINKOPTS + linkopts,
        target_compatible_with = _ANDROID,
        deps = [":%s_objs" % name],
    )
    stripped_shared_library(
        name = name + "_so",
        src = ":" + so,
        target_compatible_with = _ANDROID,
    )

    # rules_android rejects an android_library with deps but neither srcs nor a manifest.
    write_file(
        name = name + "_manifest",
        out = name + "/AndroidManifest.xml",
        content = ['<manifest package="%s" />' % custom_package],
        visibility = ["//visibility:private"],
    )
    android_library(
        name = name,
        custom_package = custom_package,
        manifest = ":%s_manifest" % name,
        deps = select({
            "@platforms//os:android": [":%s_so" % name],
            "//conditions:default": [],
        }),
        **kwargs
    )

def _android_platforms_split_impl(settings, _attr):
    # The settings rules_android's split transition gives android_binary's deps: the libraries
    # build with the flags of the ones in the APK (same build IDs, so crash reports match).
    platforms = settings["@rules_android//flags:android_platforms"] or settings["//command_line_option:android_platforms"]
    if not platforms:
        fail("native_debug_symbols needs --android_platforms (see .bazelrc)")
    return {
        str(platform): {
            "//command_line_option:android_platforms": [],
            "//command_line_option:dynamic_mode": "off",
            "//command_line_option:platforms": [str(platform)],
            "@rules_android//flags:android_platforms": [],
        }
        for platform in platforms
    }

_android_platforms_split = transition(
    implementation = _android_platforms_split_impl,
    inputs = [
        "//command_line_option:android_platforms",
        "@rules_android//flags:android_platforms",
    ],
    outputs = [
        "//command_line_option:android_platforms",
        "//command_line_option:dynamic_mode",
        "//command_line_option:platforms",
        "@rules_android//flags:android_platforms",
    ],
)

def _native_debug_symbols_impl(ctx):
    outputs = []
    for platform, libraries in ctx.split_attr.libraries.items():
        abi = Label(platform).name
        for library in libraries:
            unstripped = library[NativeDebugSymbolsInfo].library
            out = ctx.actions.declare_file("%s/%s/%s" % (ctx.label.name, abi, unstripped.basename))
            ctx.actions.symlink(output = out, target_file = unstripped)
            outputs.append(out)
    return [DefaultInfo(files = depset(outputs))]

native_debug_symbols = rule(
    implementation = _native_debug_symbols_impl,
    doc = """The unstripped native libraries, as <name>/<abi>/lib<x>.so for each ABI in
    --android_platforms: upload them for crash symbolication (Play Console, Crashlytics).""",
    attrs = {
        "libraries": attr.label_list(
            cfg = _android_platforms_split,
            providers = [NativeDebugSymbolsInfo],
            doc = "The :<name>_so targets of android_jni_library.",
        ),
    },
)
