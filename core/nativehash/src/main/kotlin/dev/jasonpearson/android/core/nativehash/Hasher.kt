/*
 * MIT License
 *
 * Copyright (c) 2026 Jason Pearson
 *
 * Permission is hereby granted, free of charge, to any person obtaining a copy
 * of this software and associated documentation files (the "Software"), to deal
 * in the Software without restriction, including without limitation the rights
 * to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 * copies of the Software, and to permit persons to whom the Software is
 * furnished to do so, subject to the following conditions:
 *
 * The above copyright notice and this permission notice shall be included in all
 * copies or substantial portions of the Software.
 *
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 * IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 * FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 * AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 * LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 * OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
 * SOFTWARE.
 */
package dev.jasonpearson.android.core.nativehash

/**
 * A 64-bit FNV-1a hash of a byte array. Code depends on this interface, so JVM unit tests use
 * [Fnv1a64] (or a fake) while the app uses [NativeHasher], which calls into C++ through JNI.
 */
fun interface Hasher {
    fun hash(bytes: ByteArray): Long
}

/** The pure Kotlin FNV-1a 64: the reference the native implementation must match. */
object Fnv1a64 : Hasher {
    const val OFFSET_BASIS: Long = -0x340d631b7bdddcdbL // 0xcbf29ce484222325
    const val PRIME: Long = 0x100000001b3L

    override fun hash(bytes: ByteArray): Long {
        var hash = OFFSET_BASIS
        for (byte in bytes) {
            hash = (hash xor (byte.toLong() and 0xffL)) * PRIME
        }
        return hash
    }
}

/** A hex fingerprint of some content, computed with any [Hasher]. */
class ContentFingerprint(private val hasher: Hasher) {
    fun of(text: String): String =
        hasher.hash(text.encodeToByteArray()).toULong().toString(16).padStart(16, '0')
}
