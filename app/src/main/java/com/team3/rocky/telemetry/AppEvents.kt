package com.team3.rocky.telemetry

import android.content.Context
import android.os.Build
import com.team3.rocky.BuildConfig
import com.team3.rocky.auth.AuthRepository
import com.team3.rocky.server.ServerSettings
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

/**
 * App events for the beta week (Beta Testing Plan 3.2, I5): funnel steps, feature use, progress the
 * user saw, errors shown, and response times measured on the phone. They go to POST /events.
 *
 * - [log] never blocks and never throws: telemetry must not break the app.
 * - Events wait in a file, so a phone that is offline sends them later (or after a restart).
 * - Sent every [EVERY_MS] while the app is open, as soon as [SOON] events wait, and when the app
 *   goes to the background or the user logs out.
 * - Each event keeps the login it happened under, so events never move to another account.
 * - No email, nickname, song title, file name or audio is ever sent (plan 3.6; see [EventNames]).
 */
object AppEvents {
    const val EVERY_MS = 30_000L
    const val SOON = 20

    private val queue = EventQueue()
    private var store: EventFile? = null
    private var app: Context? = null
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val sending = Mutex()
    @Volatile private var started = false

    /** Called once from MainActivity: loads events left from the last run and starts the timer. */
    fun start(ctx: Context) {
        if (started) return
        started = true
        val context = ctx.applicationContext
        app = context
        val file = EventFile(File(context.filesDir, "app_events.jsonl"))
        store = file
        scope.launch {
            queue.addAll(file.read())
            while (true) {
                delay(EVERY_MS)
                if (visible) flush()
            }
        }
    }

    /** Whether the app is on screen (MainActivity). The timer sends only then. */
    @Volatile var visible = false

    /**
     * Records [name] with [props]. [jobId] is the server job number (12 hex digits) or null.
     * Unknown names and personal property names are dropped here, as on the server.
     */
    fun log(name: String, jobId: String? = null, props: Map<String, Any?> = emptyMap()) {
        runCatching {
            if (name !in EventNames.ALL) return
            val context = app ?: return
            val event = QueuedEvent(
                name = name,
                at = System.currentTimeMillis(),
                jobId = EventNames.jobId(jobId),
                props = EventNames.props(props).toString(),
                token = AuthRepository.token(context),
            )
            queue.add(event)
            scope.launch {
                save()
                if (queue.size >= SOON) flush()
            }
        }
    }

    /** The screen on top now (fixed English names, see RockyApp.screenName). Also used for crash reports. */
    @Volatile var screen: String = "start"
        private set

    /** Called when the screen on top changes: records screen_view once per change. */
    fun screen(name: String) {
        if (name == screen) return
        screen = name
        screenListener?.invoke(name)
        log("screen_view", props = mapOf("screen" to name))
    }

    /** Another place that wants the current screen (Crashlytics custom key). */
    @Volatile var screenListener: ((String) -> Unit)? = null

    /** An error message was shown to the user: where, and a short fixed code (never the message text). */
    fun error(code: String, jobId: String? = null) {
        log("error_shown", jobId, mapOf("screen" to screen, "error_code" to code))
    }

    /** When the user tapped to open a result, so result_opened can tell how long the first page took. */
    @Volatile var resultTappedAt: Long = 0L

    /** Sends what is waiting now (app to background, logout). Returns at once. */
    fun flushSoon() {
        if (app == null) return
        scope.launch { flush() }
    }

    private fun save() { store?.write(queue.snapshot()) }

    private suspend fun flush() {
        val context = app ?: return
        if (!sending.tryLock()) return   // one send at a time; the next timer tick takes the rest
        try {
            val base = ServerSettings.url(context).trim().trimEnd('/')
            if (base.isBlank()) return
            val key = ServerSettings.key(context)
            for (batch in queue.batches()) {
                val outcome = outcomeOf(post(base, key, batch))
                if (outcome == SendOutcome.KEEP) break  // offline or server trouble: keep the rest in order
                queue.remove(batch.events)
                save()
            }
        } finally {
            sending.unlock()
        }
    }

    /**
     * Response code of POST /events, or null if the server could not be reached. Like the other
     * requests (server/FrontGate.kt), a bounce from the old http entrance is passed and the request
     * sent again: GET /health through the redirect, then the same POST.
     */
    private fun post(base: String, key: String, batch: EventBatch): Int? {
        val body = eventsBody(batch, BuildConfig.VERSION_NAME, device(), os()).toString().toByteArray(Charsets.UTF_8)
        return try {
            var attempt = 1
            var code = send(base, key, batch.token, body)
            while (isBounce(code) && attempt < ATTEMPTS) {
                warm(base, key)
                attempt++
                code = send(base, key, batch.token, body)
            }
            code
        } catch (e: IOException) {
            null
        }
    }

    private fun send(base: String, key: String, token: String?, body: ByteArray): Int {
        val c = (URL("$base/events").openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            connectTimeout = 10_000
            readTimeout = 20_000
            instanceFollowRedirects = false
            doOutput = true
            setRequestProperty("Content-Type", "application/json; charset=utf-8")
            if (key.isNotBlank()) setRequestProperty("X-Rocky-Key", key)
            if (!token.isNullOrBlank()) setRequestProperty("Authorization", "Bearer $token")
        }
        c.outputStream.use { it.write(body) }
        val code = c.responseCode
        if (isBounce(code)) {
            runCatching { (c.errorStream ?: c.inputStream)?.use { it.readBytes() } }  // kept in the pool for the retry
            return code
        }
        runCatching { (if (code in 200..299) c.inputStream else c.errorStream)?.use { it.readBytes() } }
        c.disconnect()
        return code
    }

    private const val ATTEMPTS = 3
    private fun isBounce(code: Int) = code == 301 || code == 302 || code == 303 || code == 307 || code == 308

    private fun warm(base: String, key: String) {
        runCatching {
            val c = (URL("$base/health").openConnection() as HttpURLConnection).apply {
                connectTimeout = 5_000
                readTimeout = 5_000
                instanceFollowRedirects = true
                if (key.isNotBlank()) setRequestProperty("X-Rocky-Key", key)
            }
            (if (c.responseCode in 200..299) c.inputStream else c.errorStream)?.use { it.readBytes() }
        }
    }

    // Same device details as a bug report (BugReportDialog), so the two can be read side by side.
    private fun device() = "${Build.MANUFACTURER} ${Build.MODEL}".trim()
    private fun os() = "Android ${Build.VERSION.RELEASE}"
}
