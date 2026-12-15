package com.team3.rocky.progress

import kotlin.test.*

class MobileProgressTest {
    @Test fun stageBoundariesAndEstimates() {
        val bar = MobileProgress()
        bar.observe("TRANSCRIBE", 1, 100, 300)
        assertEquals(-1, bar.remaining)
        bar.observe("TRANSCRIBE", 10, 100, 360)
        bar.observe("TRANSCRIBE", 11, 100, 350)
        assertEquals(350, bar.remaining)
        bar.observe("TRANSCRIBE", 12, 100, 660)
        assertEquals(-1, bar.remaining)
        repeat(60) { bar.tick(1f) }
        val before = bar.tick(1f)
        assertTrue(before in 13..58)
        bar.observe("BEATS", 0, 1, 90)
        repeat(15) { bar.tick(1f) }
        assertTrue(bar.tick(1f) in 58..62)
        bar.observe("ARRANGE", 1, 1, 0)
        repeat(60) { bar.tick(1f) }
        assertEquals(99, bar.tick(1f))
    }
}
