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

import androidx.compose.runtime.Composable
import com.github.takahirom.roborazzi.RoborazziOptions
import com.github.takahirom.roborazzi.captureRoboImage
import java.io.File

/**
 * Screenshot tests' goldens, in the module's src/test/screenshots/.
 *
 * Under Bazel (TEST_SRCDIR is set), `bazel test` compares each capture with its golden and fails on
 * any changed pixel. The diff (`<name>_compare.png`) and the new image (`<name>_actual.png`) go to
 * the test's undeclared outputs (bazel-testlogs/<package>/tests/test.outputs/). `bazel test
 * --config=record-screenshots` sets ROBORAZZI_RECORD and runs the test unsandboxed, in Bazel's
 * execution root, whose top-level directories link to the workspace's: the captures overwrite the
 * goldens in the workspace instead. Under Gradle, Roborazzi's own system properties decide; without
 * them a capture does nothing.
 */
internal object Screenshots {
    private const val GOLDENS = "src/test/screenshots"

    // "//foundation/designsystem:tests" -> "foundation/designsystem"
    private val bazelPackage: String? =
        System.getenv("TEST_TARGET")?.removePrefix("//")?.substringBefore(":")
    // <execroot>/_main/bazel-out/<config>/bin/<package>/tests.runfiles -> <execroot>/_main
    private val recordRoot: String? =
        System.getenv("ROBORAZZI_RECORD")?.let {
            val runfiles = System.getenv("TEST_SRCDIR").orEmpty()
            check("/bazel-out/" in runfiles) {
                "Recording runs the test in the execution root: use --config=record-screenshots"
            }
            runfiles.substringBefore("/bazel-out/")
        }

    init {
        if (bazelPackage != null) {
            val task = if (recordRoot != null) "roborazzi.test.record" else "roborazzi.test.verify"
            System.setProperty(task, "true")
            System.getenv("TEST_UNDECLARED_OUTPUTS_DIR")?.let {
                System.setProperty("roborazzi.compare.output.dir", it)
            }
        }
    }

    fun golden(name: String): File =
        when {
            bazelPackage == null -> File("$GOLDENS/$name.png")
            recordRoot != null -> File(recordRoot, "$bazelPackage/$GOLDENS/$name.png")
            // A test runs in the main repository's runfiles directory.
            else -> File("$bazelPackage/$GOLDENS/$name.png")
        }

    /** Renders [content] and compares it with (or records) the golden [name].png. */
    fun capture(name: String, content: @Composable () -> Unit) {
        captureRoboImage(
            file = golden(name),
            // Any changed pixel fails.
            roborazziOptions =
                RoborazziOptions(
                    compareOptions = RoborazziOptions.CompareOptions(changeThreshold = 0f)
                ),
            content = content,
        )
    }
}
