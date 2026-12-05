package com.team3.rocky.telemetry

import android.content.Context
import android.os.Build
import com.team3.rocky.BuildConfig
import com.team3.rocky.auth.AuthRepository
import com.team3.rocky.server.ServerSettings
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withTimeoutOrNull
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
    private val saving = Mutex()
    @Volatile private var started = false

    /** Called once from MainActivity: loads events left from the last run and starts the timer. */
    fun start(ctx: Context) {
        if (started) return
        started = true
        val context = ctx.applicationContext
        val file = EventFile(File(context.filesDir, "app_events.jsonl"))
        // Read before anything can be logged and saved: a save racing this read would overwrite
        // the events left from the last run. The file is small (at most CAPACITY short lines).
        queue.addAll(file.read())
        store = file
        app = context
        scope.launch {
            while (true) {
                delay(EVERY_MS)
                if (visible) flush()
            }
        }
    }

    /** Whether the app is on screen (MainActivity). The timer sends only then. */
    @Volatile var visible = false

    /**
     * 이 휴대폰에서 약관에 동의했는지 (회원가입·로그인 때 동의). 동의 전 기록은 모으지도 보내지도 않는다.
     * MainActivity가 켤 때 정하고, FirstRun.agreedBySignIn이 켠다.
     */
    @Volatile var consented = false

    /**
     * Records [name] with [props]. [jobId] is the server job number (12 hex digits) or null.
     * Unknown names and personal property names are dropped here, as on the server.
     */
    fun log(name: String, jobId: String? = null, props: Map<String, Any?> = emptyMap()) {
        runCatching {
            if (!consented) return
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

    /**
     * The app itself is about to open another app's screen (file or photo picker). That stops
     * MainActivity although the user has not left, so the next stop and start are not recorded as
     * leaving (job_left) and coming back (app_open).
     */
    fun pickerOpened() { picking = true }
    @Volatile private var picking = false

    /** MainActivity.onStart. */
    fun appShown() {
        visible = true
        if (picking) { picking = false; return }
        log("app_open")
    }

    /** MainActivity.onStop; [running] are the server job numbers of songs still being made. */
    fun appHidden(running: List<String?>) {
        visible = false
        if (picking) return
        // the user leaves while songs are being made (Beta Testing Plan Q2: do they think it is stuck?)
        running.forEach { log("job_left", it) }
        flushSoon()
    }

    /**
     * Before logging out: sends what is waiting, so the events are stored under the account
     * they happened in before the server revokes its login. After [timeoutMs] no new batch is sent;
     * a request already on the wire still finishes first (its own 10 s connect / 20 s read timeouts,
     * as the HTTP call cannot be interrupted). Blocking, so call it off the main thread
     * (AuthRepository.logout runs it on its own thread).
     */
    fun flushBeforeLogout(timeoutMs: Long = 3_000) {
        if (app == null) return
        runBlocking { withTimeoutOrNull(timeoutMs) { flush(wait = true) } }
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

    // One writer at a time: concurrent writes to the same .tmp file could interleave. The snapshot is
    // taken inside the lock, so the last write always has the latest queue.
    private suspend fun save() = saving.withLock { store?.write(queue.snapshot()) }

    /** Sends the waiting batches. [wait]: wait for a send already running instead of leaving it to the next tick. */
    private suspend fun flush(wait: Boolean = false) {
        val context = app ?: return
        if (wait) sending.lock() else if (!sending.tryLock()) return   // one send at a time
        try {
            val base = ServerSettings.url(context).trim().trimEnd('/')
            if (base.isBlank()) return
            val key = ServerSettings.key(context)
            for (batch in queue.batches()) {
                // checked before each batch: the logout deadline (flushBeforeLogout) stops the loop here
                currentCoroutineContext().ensureActive()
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
