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
package dev.jasonpearson.android.feature.widget

import android.content.Context
import android.util.Xml
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import org.xmlpull.v1.XmlPullParser

/** Runs under Robolectric: the module's resources and merged manifest are available. */
@RunWith(RobolectricTestRunner::class)
class WidgetResourcesTest {
    private val context: Context
        get() = RuntimeEnvironment.getApplication()

    @Test
    fun loadsModuleStringResource() {
        assertEquals("Latest article", context.getString(R.string.latest_article_widget_label))
    }

    @Test
    fun widgetMinimumSizeAtDefaultDensity() {
        assertEquals(250 to 110, latestArticleWidgetMinSizePx())
    }

    @Test
    @Config(qualifiers = "xxhdpi")
    fun widgetMinimumSizeAtXxhdpi() {
        // 250dp x 110dp at 3 px per dp.
        assertEquals(750 to 330, latestArticleWidgetMinSizePx())
    }

    private fun latestArticleWidgetMinSizePx(): Pair<Int, Int> {
        context.resources.getXml(R.xml.latest_article_widget_info).use { parser ->
            var event = parser.next()
            while (event != XmlPullParser.START_TAG) event = parser.next()
            val attrs =
                context.obtainStyledAttributes(
                    Xml.asAttributeSet(parser),
                    intArrayOf(android.R.attr.minWidth, android.R.attr.minHeight),
                )
            try {
                return attrs.getDimensionPixelSize(0, -1) to attrs.getDimensionPixelSize(1, -1)
            } finally {
                attrs.recycle()
            }
        }
    }
}
