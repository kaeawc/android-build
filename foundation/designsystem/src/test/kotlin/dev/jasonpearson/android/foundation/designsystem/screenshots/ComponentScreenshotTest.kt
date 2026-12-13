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
package dev.jasonpearson.android.foundation.designsystem.screenshots

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.unit.dp
import dev.jasonpearson.android.foundation.designsystem.components.BrandLogo
import dev.jasonpearson.android.foundation.designsystem.components.EmptyContent
import dev.jasonpearson.android.foundation.designsystem.components.ErrorContent
import dev.jasonpearson.android.foundation.designsystem.components.PrimaryButton
import dev.jasonpearson.android.foundation.designsystem.screenshots.Screenshots.assertMatchesGolden
import dev.jasonpearson.android.foundation.designsystem.screenshots.Screenshots.record
import dev.jasonpearson.android.foundation.designsystem.screenshots.Screenshots.verify
import dev.jasonpearson.android.foundation.designsystem.theme.AndroidBuildTheme
import org.junit.Assert.assertThrows
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/**
 * Screenshot tests of the design-system components, light and dark, against the goldens in
 * src/test/screenshots (Screenshots). Rendered by Robolectric's native graphics at mdpi, so 1 dp is
 * 1 px. Goldens are recorded on Linux, where CI compares them; text may render differently on
 * macOS.
 */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(qualifiers = "w360dp-h640dp-mdpi")
class ComponentScreenshotTest {
    @get:Rule val compose = createComposeRule()

    @get:Rule val temporary = TemporaryFolder()

    @Test fun primaryButtonLight() = component("PrimaryButton_light", dark = false) { Button() }

    @Test fun primaryButtonDark() = component("PrimaryButton_dark", dark = true) { Button() }

    @Test fun errorContentLight() = component("ErrorContent_light", dark = false) { Error() }

    @Test fun errorContentDark() = component("ErrorContent_dark", dark = true) { Error() }

    @Test fun emptyContentLight() = component("EmptyContent_light", dark = false) { Empty() }

    @Test fun emptyContentDark() = component("EmptyContent_dark", dark = true) { Empty() }

    @Test fun brandLogo() = component("BrandLogo", dark = false) { BrandLogo(Modifier.size(96.dp)) }

    /** The comparison has no tolerance: moving a 1 px square by one pixel fails it. */
    @Test
    fun onePixelChangeFails() {
        var moved by mutableStateOf(false)
        compose.setContent {
            Box(Modifier.size(4.dp).background(Color.White)) {
                Box(
                    Modifier.offset(x = if (moved) 1.dp else 0.dp)
                        .size(1.dp)
                        .background(Color.Black)
                )
            }
        }
        val golden = temporary.root.resolve("square.png")
        val diffs = temporary.newFolder("diffs").path
        compose.onRoot().record(golden)
        compose.onRoot().verify(golden, diffs)

        moved = true
        compose.waitForIdle()
        assertThrows(AssertionError::class.java) { compose.onRoot().verify(golden, diffs) }
    }

    private fun component(name: String, dark: Boolean, content: @Composable () -> Unit) {
        compose.setContent {
            AndroidBuildTheme(darkTheme = dark) {
                Surface { Box(Modifier.padding(16.dp)) { content() } }
            }
        }
        compose.onRoot().assertMatchesGolden(name)
    }

    @Composable private fun Button() = PrimaryButton(text = "Continue", onClick = {})

    @Composable
    private fun Error() =
        Box(Modifier.size(width = 280.dp, height = 160.dp)) {
            ErrorContent(message = "Couldn't load posts.", onRetry = {})
        }

    @Composable
    private fun Empty() =
        Box(Modifier.size(width = 280.dp, height = 120.dp)) {
            EmptyContent(message = "No posts yet.")
        }
}
