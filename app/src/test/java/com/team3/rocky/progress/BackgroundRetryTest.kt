// Draft written with Claude (AI), 2026-12-05: PR #93 review (jack030622)
package com.team3.rocky.progress

import com.team3.rocky.server.ApiException
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.fail
import org.junit.Test
import java.io.IOException

/**
 * A song that finishes while the app is in the background: the result download fails because Android blocks
 * the app's network. It must wait for the app to come back and download then, not count as "internet lost".
 */
class BackgroundRetryTest {
    @Test fun downloadThatFailsInTheBackgroundIsDoneWhenTheAppIsBack() {
        var checks = 0
        val visible = { ++checks > 2 }  // hidden when the error comes, back on screen a moment later
        var tries = 0
        val out = runBlocking {
            retryWhenBackOnScreen(visible, { true }, waitMs = 0) {
                if (++tries == 1) throw IOException("blocked in the background")
                "downloaded"
            }
        }
        assertEquals("downloaded", out)
        assertEquals(2, tries)
    }

    @Test fun errorThatShowsUpAfterTheUserCameBackStillCountsAsBackground() {
        // The download timed out while the app was hidden; the user is back on screen when the error arrives.
        var visible = true
        var now = 1_000L
        var tries = 0
        val out = runBlocking {
            retryWhenBackOnScreen({ visible }, { true }, lastHiddenAt = { 1_500L }, waitMs = 0, clock = { now }) {
                if (++tries == 1) { now = 2_000L; throw IOException("timed out") }
                "downloaded"
            }
        }
        assertEquals("downloaded", out)
    }

    @Test fun waitsAsLongAsTheAppStaysInTheBackground() {
        var checks = 0
        val visible = { ++checks > 5 }
        var tries = 0
        runBlocking { retryWhenBackOnScreen(visible, { true }, waitMs = 0) { if (++tries == 1) throw IOException("x") } }
        assertEquals(2, tries)
    }

    @Test fun errorWhileTheAppIsOnScreenIsStillAnInternetLoss() {
        assertThrows { retryWhenBackOnScreen({ true }, { true }, waitMs = 0) { throw IOException("offline") } }
    }

    @Test fun refusalsAndUploadErrorsAreNotRetried() {
        assertThrows { retryWhenBackOnScreen({ false }, { true }, waitMs = 0) { throw ApiException(404, "gone") } }
        assertThrows { retryWhenBackOnScreen({ false }, { true }, waitMs = 0) { throw FileGoneException() } }
        assertThrows { retryWhenBackOnScreen({ false }, { false }, waitMs = 0) { throw IOException("upload") } }
    }

    private fun assertThrows(block: suspend () -> Unit) {
        try {
            runBlocking { block() }
            fail("expected IOException")
        } catch (_: IOException) {
        }
    }
}
