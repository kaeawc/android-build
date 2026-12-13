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
package dev.jasonpearson.android

import androidx.test.ext.junit.runners.AndroidJUnit4
import dev.jasonpearson.android.core.nativehash.Fnv1a64
import dev.jasonpearson.android.core.nativehash.NativeHasher
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith

/** Calls into libnativehash.so through JNI: the APK packages it for the device's ABI. */
@RunWith(AndroidJUnit4::class)
class NativeHasherTest {
    @Test
    fun nativeHashMatchesTheKotlinReference() {
        for (text in listOf("", "a", "foobar", "16 KB pages")) {
            val bytes = text.encodeToByteArray()
            assertEquals(text, Fnv1a64.hash(bytes), NativeHasher.hash(bytes))
        }
    }
}
