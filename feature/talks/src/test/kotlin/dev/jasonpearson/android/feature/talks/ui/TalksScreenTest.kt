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

package dev.jasonpearson.android.feature.talks.ui

import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.assert
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import dev.jasonpearson.android.core.network.NetworkResult
import dev.jasonpearson.android.data.talks.Talk
import dev.jasonpearson.android.data.talks.TalkLink
import dev.jasonpearson.android.data.talks.TalkLinkKind
import dev.jasonpearson.android.data.talks.TalksRepository
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

/** The Talks screen rendered on the JVM: Compose UI tests under Robolectric, no device. */
@RunWith(RobolectricTestRunner::class)
class TalksScreenTest {
    @get:Rule val compose = createComposeRule()

    @Test
    fun contentGroupsTalksUnderYearHeadings() {
        val talks =
            listOf(
                Talk(
                    title = "Building with Bazel",
                    event = "Droidcon",
                    date = "2024",
                    imageUrl = null,
                    links = listOf(TalkLink("Watch", "https://example.com/v", TalkLinkKind.WATCH)),
                ),
                Talk("Gradle at scale", "KotlinConf", "2023", null, emptyList()),
            )
        compose.setContent { TalksScreen(FakeTalksRepository(NetworkResult.Success(talks))) }

        compose.onNodeWithText("2024").assertIsDisplayed().assert(isHeading)
        compose.onNodeWithText("Building with Bazel").assertIsDisplayed()
        compose.onNodeWithText("Droidcon · 2024").assertIsDisplayed()
        compose.onNodeWithText("Watch").assertIsDisplayed()
        compose.onNodeWithText("2023").assertIsDisplayed().assert(isHeading)
        compose.onNodeWithText("Gradle at scale").assertIsDisplayed()
    }

    @Test
    fun emptyListShowsEmptyMessage() {
        compose.setContent { TalksScreen(FakeTalksRepository(NetworkResult.Success(emptyList()))) }

        compose.onNodeWithText("No talks yet.").assertIsDisplayed()
    }

    @Test
    fun retryAfterErrorLoadsTalks() {
        val repository =
            FakeTalksRepository(
                NetworkResult.Failure(IllegalStateException("offline")),
                NetworkResult.Success(listOf(Talk("Undated talk", null, null, null, emptyList()))),
            )
        compose.setContent { TalksScreen(repository) }

        compose.onNodeWithText("offline").assertIsDisplayed()
        compose.onNodeWithText("Retry").performClick()

        compose.onNodeWithText("Undated talk").assertIsDisplayed()
        // A single group of undated talks gets no heading.
        compose.onNodeWithText("Other").assertDoesNotExist()
        assertEquals(listOf(false, false), repository.forceRefreshCalls)
    }

    private class FakeTalksRepository(vararg results: NetworkResult<List<Talk>>) : TalksRepository {
        private val results = ArrayDeque(results.toList())
        val forceRefreshCalls = mutableListOf<Boolean>()

        override suspend fun talks(forceRefresh: Boolean): NetworkResult<List<Talk>> {
            forceRefreshCalls += forceRefresh
            return results.removeFirst()
        }
    }

    private companion object {
        val isHeading = SemanticsMatcher.keyIsDefined(SemanticsProperties.Heading)
    }
}
