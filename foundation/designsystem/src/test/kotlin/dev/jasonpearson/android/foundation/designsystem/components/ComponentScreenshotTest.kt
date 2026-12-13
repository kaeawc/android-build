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
package dev.jasonpearson.android.foundation.designsystem.components

import androidx.compose.foundation.layout.size
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import dev.jasonpearson.android.foundation.designsystem.theme.AndroidBuildTheme
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/** Screenshot goldens of the design system's components, light and dark (see [Screenshots]). */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(qualifiers = "w360dp-h640dp-mdpi")
class ComponentScreenshotTest {
    @Test
    fun primaryButton() {
        themed("primary_button") { PrimaryButton(text = "Continue", onClick = {}) }
    }

    @Test
    fun errorContentWithRetry() {
        themed("error_content") {
            ErrorContent(
                message = "Couldn't load this page.",
                modifier = Modifier.size(360.dp, 200.dp),
                onRetry = {},
            )
        }
    }

    @Test
    fun emptyContent() {
        themed("empty_content") {
            EmptyContent(message = "Nothing here yet.", modifier = Modifier.size(360.dp, 160.dp))
        }
    }

    @Test
    fun brandLogo() {
        themed("brand_logo") { BrandLogo(modifier = Modifier.size(96.dp)) }
    }

    private fun themed(name: String, content: @Composable () -> Unit) {
        for (dark in listOf(false, true)) {
            Screenshots.capture(if (dark) "${name}_dark" else name) {
                AndroidBuildTheme(darkTheme = dark) { Surface { content() } }
            }
        }
    }
}
