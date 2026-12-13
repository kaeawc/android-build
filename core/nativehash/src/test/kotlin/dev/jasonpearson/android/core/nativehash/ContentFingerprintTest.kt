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

import org.junit.Assert.assertEquals
import org.junit.Test

class ContentFingerprintTest {
    @Test
    fun fnv1a64MatchesPublishedVectors() {
        assertEquals(0xcbf29ce484222325uL.toLong(), Fnv1a64.hash(byteArrayOf()))
        assertEquals(0xaf63dc4c8601ec8cuL.toLong(), Fnv1a64.hash("a".encodeToByteArray()))
        assertEquals(0x85944171f73967e8uL.toLong(), Fnv1a64.hash("foobar".encodeToByteArray()))
    }

    @Test
    fun fingerprintIsZeroPaddedHexOfTheHash() {
        val fingerprint = ContentFingerprint { bytes -> bytes.size.toLong() }

        assertEquals("0000000000000006", fingerprint.of("foobar"))
    }

    @Test
    fun fingerprintUsesTheUnsignedHash() {
        assertEquals("af63dc4c8601ec8c", ContentFingerprint(Fnv1a64).of("a"))
    }
}
