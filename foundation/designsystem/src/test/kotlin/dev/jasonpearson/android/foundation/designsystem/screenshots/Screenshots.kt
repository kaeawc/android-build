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

import androidx.compose.ui.test.SemanticsNodeInteraction
import com.github.takahirom.roborazzi.ExperimentalRoborazziApi
import com.github.takahirom.roborazzi.RoborazziOptions
import com.github.takahirom.roborazzi.RoborazziTaskType
import com.github.takahirom.roborazzi.ThresholdValidator
import com.github.takahirom.roborazzi.captureRoboImage
import java.io.File
import org.junit.Assert.assertTrue

/**
 * Screenshot tests' goldens: `src/test/screenshots/<name>.png` in the module, compared pixel for
 * pixel (any changed pixel fails).
 *
 * Bazel passes the goldens as data and their directory as `androidbuild.screenshots.dir` (relative
 * to the test's working directory, the runfiles root); Gradle runs tests in the module directory,
 * where the default `src/test/screenshots` is. A failed comparison writes the new image and its
 * diff with the golden to the test's undeclared outputs under Bazel (test.outputs/roborazzi beside
 * test.xml), and to `build/outputs/roborazzi` under Gradle.
 *
 * `ANDROIDBUILD_RECORD_SCREENSHOTS=<root>` records instead: each golden is written under `<root>`,
 * the workspace root under Bazel (`--config=record-screenshots`, docs/bazel.md).
 */
@OptIn(ExperimentalRoborazziApi::class)
object Screenshots {
    private const val RECORD_ENV = "ANDROIDBUILD_RECORD_SCREENSHOTS"

    private val directory =
        System.getProperty("androidbuild.screenshots.dir") ?: "src/test/screenshots"

    private val recordRoot: String? = System.getenv(RECORD_ENV)?.takeIf { it.isNotEmpty() }

    private val diffDirectory =
        System.getenv("TEST_UNDECLARED_OUTPUTS_DIR")?.let { "$it/roborazzi" }
            ?: "build/outputs/roborazzi"

    /** Compares the node's image with golden [name], or records it when recording. */
    fun SemanticsNodeInteraction.assertMatchesGolden(name: String) {
        val root = recordRoot
        if (root != null) {
            record(File(File(root, directory), "$name.png"))
            return
        }
        verify(File(directory, "$name.png"))
    }

    /** Writes the node's image to [golden]. */
    fun SemanticsNodeInteraction.record(golden: File) {
        golden.parentFile?.mkdirs()
        captureRoboImage(golden, options(RoborazziTaskType.Record, diffDirectory))
    }

    /**
     * Fails unless the node's image matches [golden] exactly, writing the new image and the diff to
     * [diffs] when it doesn't.
     */
    fun SemanticsNodeInteraction.verify(golden: File, diffs: String = diffDirectory) {
        assertTrue(
            "No golden at $golden: record it with bazel test --config=record-screenshots (docs/bazel.md)",
            golden.isFile,
        )
        captureRoboImage(golden, options(RoborazziTaskType.Verify, diffs))
    }

    private fun options(taskType: RoborazziTaskType, diffs: String) =
        RoborazziOptions(
            taskType = taskType,
            compareOptions =
                RoborazziOptions.CompareOptions(
                    outputDirectoryPath = diffs,
                    resultValidator = ThresholdValidator(0f),
                ),
        )
}
