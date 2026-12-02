package com.team3.rocky.telemetry

import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * App events for the beta (Beta Testing Plan 3.2, I5). Kept apart from Android so it can be unit tested:
 * which events exist, what a property may hold, how events wait on the phone and how they are batched.
 *
 * The server (server/rocky_server/telemetry.py) is the reference: it drops unknown names and personal
 * property names too, but checking here keeps typos and personal data off the network in the first place.
 */
object EventNames {
    /** Same names as EVENT_NAMES in telemetry.py; a unit test reads that file to keep the two equal. */
    val ALL: Set<String> = setOf(
        "app_open", "screen_view", "signup_done", "login_done", "mode_chosen", "instruments_chosen",
        "file_picked", "file_rejected", "upload_done", "upload_failed", "progress_shown",
        "job_left", "job_cancelled", "retry_tapped", "same_file_uploaded", "result_opened",
        "playback_started", "part_switched", "page_turned", "key_change_requested", "key_change_ready",
        "rating_sent", "library_opened", "band_created", "band_joined", "band_shared", "guide_opened",
        "bug_report_sent", "error_shown",
    )

    /** Property names never sent (plan 3.6: no email, nickname, song audio or file name); as PERSONAL on the server. */
    val PERSONAL: Set<String> = setOf(
        "email", "nickname", "name", "title", "filename", "file_name", "file", "path",
        "contact", "password", "token", "comment", "what", "steps",
    )

    private val PROP_NAME = Regex("[a-z][a-z0-9_]{0,39}")
    private val JOB_ID = Regex("[0-9a-f]{12}")
    const val MAX_PROPS = 12
    const val MAX_TEXT = 80
    const val MAX_LIST = 8

    /** Server job number if it has the server's form (12 hex digits), else null. */
    fun jobId(id: String?): String? = id?.takeIf { JOB_ID.matches(it) }

    /** Properties as they may be sent: allowed names, scalar values or short lists, nothing personal. */
    fun props(raw: Map<String, Any?>): JSONObject {
        val out = JSONObject()
        for ((key, value) in raw) {
            if (out.length() >= MAX_PROPS) break
            if (!PROP_NAME.matches(key) || key in PERSONAL) continue
            val clean = value(value) ?: continue
            out.put(key, clean)
        }
        return out
    }

    private fun value(v: Any?): Any? = when (v) {
        null -> null
        is Boolean -> v
        is Int, is Long -> v
        is Float -> v.toDouble().takeIf { it.isFinite() }
        is Double -> v.takeIf { it.isFinite() }
        is Number -> v.toLong()
        is String -> v.take(MAX_TEXT)
        is Collection<*> -> JSONArray(v.take(MAX_LIST).mapNotNull { if (it is Collection<*>) null else value(it) })
        is Enum<*> -> v.name.lowercase()
        else -> null
    }
}

/** One event waiting on the phone. [token] is the login at the time it happened (null: not logged in). */
data class QueuedEvent(
    val name: String,
    val at: Long,
    val jobId: String?,
    val props: String,
    val token: String?,
) {
    fun toJson(): JSONObject = JSONObject().put("name", name).put("at", at)
        .apply { if (jobId != null) put("job_id", jobId) }
        .put("props", JSONObject(props))

    fun toLine(): String = JSONObject().put("n", name).put("a", at).put("j", jobId ?: JSONObject.NULL)
        .put("p", props).put("t", token ?: JSONObject.NULL).toString()

    companion object {
        fun fromLine(line: String): QueuedEvent? = runCatching {
            val o = JSONObject(line)
            QueuedEvent(
                name = o.getString("n"), at = o.getLong("a"),
                jobId = o.optString("j").takeIf { !o.isNull("j") && it.isNotEmpty() },
                props = o.optString("p", "{}"),
                token = o.optString("t").takeIf { !o.isNull("t") && it.isNotEmpty() },
            )
        }.getOrNull()
    }
}

/** A group of events sent in one POST /events: one login, at most [EventQueue.BATCH] events. */
data class EventBatch(val token: String?, val events: List<QueuedEvent>)

/**
 * Events waiting to be sent, in order, at most [capacity] (the oldest are dropped first when a phone
 * stays offline for long). Thread-safe. Persisted by [EventFile] so they survive the app being closed.
 */
class EventQueue(private val capacity: Int = CAPACITY) {
    private val items = ArrayList<QueuedEvent>()

    val size: Int @Synchronized get() = items.size

    @Synchronized fun add(event: QueuedEvent) {
        items.add(event)
        while (items.size > capacity) items.removeAt(0)
    }

    @Synchronized fun addAll(events: List<QueuedEvent>) { events.forEach(::add) }

    @Synchronized fun snapshot(): List<QueuedEvent> = items.toList()

    /**
     * The next batches to send: events of one login together (the server takes the account from the
     * request's token), in the order they happened, [BATCH] at most per request.
     */
    @Synchronized fun batches(): List<EventBatch> {
        val out = ArrayList<EventBatch>()
        var current = ArrayList<QueuedEvent>()
        var token: String? = null
        for (e in items) {
            if (current.isNotEmpty() && (e.token != token || current.size >= BATCH)) {
                out.add(EventBatch(token, current))
                current = ArrayList()
            }
            if (current.isEmpty()) token = e.token
            current.add(e)
        }
        if (current.isNotEmpty()) out.add(EventBatch(token, current))
        return out
    }

    /** Removes events that were sent (or rejected for good), matched by identity. */
    @Synchronized fun remove(sent: List<QueuedEvent>) {
        val gone = java.util.Collections.newSetFromMap(java.util.IdentityHashMap<QueuedEvent, Boolean>())
        gone.addAll(sent)
        items.removeAll { it in gone }
    }

    companion object {
        const val CAPACITY = 1000
        /** Server limit: MAX_EVENTS in telemetry.py. */
        const val BATCH = 200
    }
}

/** The waiting events as one JSON line each in a file in the app's private storage. */
class EventFile(private val file: File) {
    fun read(): List<QueuedEvent> = runCatching {
        if (!file.isFile) emptyList() else file.readLines().mapNotNull { QueuedEvent.fromLine(it) }
    }.getOrDefault(emptyList())

    fun write(events: List<QueuedEvent>) {
        runCatching {
            val tmp = File(file.parentFile, file.name + ".tmp")
            tmp.writeText(events.joinToString("") { it.toLine() + "\n" })
            if (!tmp.renameTo(file)) { file.delete(); tmp.renameTo(file) }
        }
    }
}

/** The body of POST /events (see app.py): events plus the app version, device model and OS. */
fun eventsBody(batch: EventBatch, appVersion: String, device: String, os: String): JSONObject =
    JSONObject().put("events", JSONArray(batch.events.map { it.toJson() }))
        .put("app_version", appVersion).put("device", device).put("os", os)

/** What to do with a batch after the server answered with [code] (null: no answer, e.g. offline). */
enum class SendOutcome { SENT, DROP, KEEP }

fun outcomeOf(code: Int?): SendOutcome = when {
    code == null -> SendOutcome.KEEP
    code in 200..299 -> SendOutcome.SENT
    // malformed or too large: sending again gets the same answer, so it must not block the queue
    code == 400 || code == 413 || code == 422 -> SendOutcome.DROP
    else -> SendOutcome.KEEP   // wrong key, server error, not deployed yet: try later
}
