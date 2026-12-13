// MIT License. Copyright (c) 2026 Jason Pearson. See LICENSE.
#include <jni.h>

#include <cstdint>

#include "fnv1a.h"

// NativeHasher.nativeFnv1a64 (a @JvmStatic external fun in an object, so a static method).
extern "C" JNIEXPORT jlong JNICALL
Java_dev_jasonpearson_android_core_nativehash_NativeHasher_nativeFnv1a64(JNIEnv* env, jclass,
                                                                         jbyteArray bytes) {
  const jsize size = env->GetArrayLength(bytes);
  jbyte* data = env->GetByteArrayElements(bytes, nullptr);
  if (data == nullptr) {
    return 0;  // OutOfMemoryError is pending.
  }
  const uint64_t hash =
      nativehash::Fnv1a64(reinterpret_cast<const uint8_t*>(data), static_cast<size_t>(size));
  env->ReleaseByteArrayElements(bytes, data, JNI_ABORT);
  return static_cast<jlong>(hash);
}
