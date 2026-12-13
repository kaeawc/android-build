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
package dev.jasonpearson.android.feature.about.ui

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import dev.jasonpearson.android.core.model.ContentPage
import dev.jasonpearson.android.core.network.NetworkResult
import dev.jasonpearson.android.data.about.AboutProfile
import dev.jasonpearson.android.data.about.AboutRepository
import dev.jasonpearson.android.data.about.EducationEntry
import dev.jasonpearson.android.data.about.ExperienceEntry
import dev.jasonpearson.android.data.about.SocialLinks
import dev.jasonpearson.android.data.about.TalkEntry
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

/** A Compose UI test on the JVM: AboutScreen rendered under Robolectric, no device. */
@RunWith(RobolectricTestRunner::class)
class AboutScreenTest {
    @get:Rule val compose = createComposeRule()

    private val page = ContentPage("about", "About", "<p>Builds Android apps.</p>")
    private val profile =
        AboutProfile(
            title = "Test Person",
            description = "Android engineer",
            iconUrl = null,
            socials =
                SocialLinks("https://github.com/test", "https://linkedin.com/test", null, null),
        )
    private val experience =
        listOf(ExperienceEntry("Example Co", "Staff Engineer", "2020 - now", listOf("Shipped")))

    @Test
    fun showsProfileAndExperience() {
        compose.setContent { AboutScreen(FakeAboutRepository()) }

        compose.onNodeWithText("Test Person").assertIsDisplayed()
        compose.onNodeWithText("Android engineer").assertIsDisplayed()
        compose.onNodeWithText("Staff Engineer").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("Example Co").assertIsDisplayed()
    }

    @Test
    fun errorRetryLoadsContent() {
        val repository =
            FakeAboutRepository().apply {
                pageResponse = NetworkResult.Failure(IllegalStateException("offline"))
            }
        compose.setContent { AboutScreen(repository) }

        compose.onNodeWithText("offline").assertIsDisplayed()
        repository.pageResponse = NetworkResult.Success(page)
        compose.onNodeWithText("Retry").performClick()

        compose.onNodeWithText("Test Person").assertIsDisplayed()
        assertEquals(2, repository.pageCalls)
    }

    @Test
    fun settingsActionCallsBack() {
        var clicks = 0
        compose.setContent { AboutScreen(FakeAboutRepository(), onSettingsClick = { clicks++ }) }

        compose.onNodeWithContentDescription("Settings").performClick()

        assertEquals(1, clicks)
    }

    @Test
    fun qrCodeDialogOpensAndCloses() {
        compose.setContent { AboutScreen(FakeAboutRepository()) }

        compose.onNodeWithText("Show QR code").performScrollTo().performClick()
        compose.onNodeWithText("Connect with me").assertIsDisplayed()
        compose.onNodeWithText("Close").performClick()

        compose.onNodeWithText("Connect with me").assertDoesNotExist()
    }

    private inner class FakeAboutRepository : AboutRepository {
        var pageResponse: NetworkResult<ContentPage> = NetworkResult.Success(page)
        var pageCalls = 0

        override suspend fun aboutPage(): NetworkResult<ContentPage> {
            pageCalls++
            return pageResponse
        }

        override suspend fun profile(): NetworkResult<AboutProfile> = NetworkResult.Success(profile)

        override fun experience(): List<ExperienceEntry> = experience

        override fun education(): List<EducationEntry> = emptyList()

        override fun talks(): List<TalkEntry> = emptyList()
    }
}
