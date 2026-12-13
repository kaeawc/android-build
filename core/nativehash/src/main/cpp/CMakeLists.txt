# Gradle (Android Studio) build of libnativehash.so; Bazel builds it from core/nativehash/BUILD.bazel.
cmake_minimum_required(VERSION 3.22.1)
project(nativehash CXX)

add_library(nativehash SHARED nativehash.cc)
target_compile_options(nativehash PRIVATE -fvisibility=hidden)
# 16 KB ELF segment alignment, as PAGE_SIZE_LINKOPTS in bazel/ndk/defs.bzl.
target_link_options(nativehash PRIVATE "-Wl,-z,max-page-size=16384")
