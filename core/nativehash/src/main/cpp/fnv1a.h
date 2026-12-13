// MIT License. Copyright (c) 2026 Jason Pearson. See LICENSE.
#pragma once

#include <cstddef>
#include <cstdint>

namespace nativehash {

// 64-bit FNV-1a. Matches Fnv1a64 in Hasher.kt.
inline uint64_t Fnv1a64(const uint8_t* data, size_t size) {
  uint64_t hash = 0xcbf29ce484222325ULL;
  for (size_t i = 0; i < size; ++i) {
    hash ^= data[i];
    hash *= 0x100000001b3ULL;
  }
  return hash;
}

}  // namespace nativehash
