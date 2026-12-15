package com.team3.rocky.progress

/** Maintain the Android progress curve between iOS status polls. */
class MobileProgress {
    private val bar = SmoothProgress().apply { started() }
    private var sample: JobProgress? = null
    private var eta = -1
    private var consecutive = 0
    val remaining: Int get() = if (consecutive >= 2) eta else -1
    val stepNumber: Int get() = sample?.stage?.index ?: 0

    fun observe(stage: String, completed: Int, total: Int, seconds: Int) {
        val next = Stage.entries.firstOrNull { it.name == stage } ?: return
        // The first few transcription chunks can give wildly different estimates.
        // Re-estimate instead of repeatedly inflating the displayed countdown.
        if (seconds < 0 || (next == Stage.TRANSCRIBE && completed < 3 && total > 3)) {
            eta = -1
            consecutive = 0
        } else {
            if (eta < 0 || seconds > eta + maxOf(20, eta / 10)) {
                consecutive = 1
                eta = seconds
            } else {
                consecutive++
                eta = minOf(eta, seconds)
            }
        }
        sample = JobProgress(next, completed, total, remaining.takeIf { it > 0 })
    }

    fun tick(delta: Float): Int = (bar.step(sample, delta.coerceIn(0f, 2f)) * 100).toInt().coerceIn(1, 99)
}
