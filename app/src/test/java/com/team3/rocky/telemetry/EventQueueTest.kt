package com.team3.rocky.telemetry

import kotlinx.serialization.json.*

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

/** App events for the beta (Beta Testing Plan 3.2, I5): names, properties, waiting on the phone, batches. */
class EventQueueTest {
    @get:Rule val tmp = TemporaryFolder()

    private fun event(name: String = "screen_view", token: String? = "t1", at: Long = 1_764_000_000_000L) =
        QueuedEvent(name, at, null, "{}", token)

    @Test fun eventNamesAreExactlyTheOnesTheServerKeeps() {
        // The server drops unknown names, so a typo here would silently lose an event.
        val source = listOf(File("../server/rocky_server/telemetry.py"), File("server/rocky_server/telemetry.py"))
            .first { it.isFile }.readText()
        val block = Regex("""EVENT_NAMES = frozenset\(\{(.*?)\}\)""", RegexOption.DOT_MATCHES_ALL).find(source)!!.groupValues[1]
        val server = Regex(""""([a-z_]+)"""").findAll(block).map { it.groupValues[1] }.toSet()
        assertEquals(server, EventNames.ALL)
        val personal = Regex("""PERSONAL = frozenset\(\{(.*?)\}\)""", RegexOption.DOT_MATCHES_ALL).find(source)!!.groupValues[1]
        assertEquals(Regex(""""([a-z_]+)"""").findAll(personal).map { it.groupValues[1] }.toSet(), EventNames.PERSONAL)
    }

    @Test fun personalAndMalformedPropertiesAreNeverSent() {
        val props = EventNames.props(mapOf(
            "screen" to "upload", "title" to "My Song", "file_name" to "song.mp3", "email" to "a@b.c",
            "nickname" to "me", "Bad-Name" to 1, "duration" to 215, "instruments" to listOf("drums", "bass"),
            "stage" to Stage.TRANSCRIBE, "nan" to Double.NaN, "nothing" to null,
        ))
        assertEquals(setOf("screen", "duration", "instruments", "stage"), props.keys)
        assertEquals("transcribe", props.getValue("stage").jsonPrimitive.content)
        assertEquals(2, props.getValue("instruments").jsonArray.size)
    }

    @Test fun longTextAndLongListsAreCut() {
        val props = EventNames.props(mapOf("error" to "x".repeat(500), "instruments" to (1..20).map { "p$it" }))
        assertEquals(EventNames.MAX_TEXT, props.getValue("error").jsonPrimitive.content.length)
        assertEquals(EventNames.MAX_LIST, props.getValue("instruments").jsonArray.size)
    }

    @Test fun onlyServerJobNumbersAreKept() {
        assertEquals("0123456789ab", EventNames.jobId("0123456789ab"))
        assertNull(EventNames.jobId("1764000000000"))  // the phone's own job id is not the server's
        assertNull(EventNames.jobId(null))
    }

    @Test fun anOfflinePhoneKeepsTheNewestEventsUpToTheCap() {
        val queue = EventQueue(capacity = 3)
        (1..5).forEach { queue.add(event(at = it.toLong())) }
        assertEquals(listOf(3L, 4L, 5L), queue.snapshot().map { it.at })
    }

    @Test fun batchesFollowTheLoginAndTheServerLimit() {
        val queue = EventQueue()
        repeat(250) { queue.add(event(token = "a")) }
        repeat(3) { queue.add(event(token = null)) }
        queue.add(event(token = "b"))
        val batches = queue.batches()
        assertEquals(listOf("a" to 200, "a" to 50, null to 3, "b" to 1), batches.map { it.token to it.events.size })
    }

    @Test fun sentEventsLeaveTheQueueAndTheRestStayInOrder() {
        val queue = EventQueue()
        val first = event(at = 1); val second = event(at = 2); val third = event(at = 3, token = "other")
        listOf(first, second, third).forEach(queue::add)
        queue.remove(queue.batches().first().events)
        assertEquals(listOf(third), queue.snapshot())
    }

    @Test fun eventsSurviveAnAppRestart() {
        val file = EventFile(File(tmp.root, "app_events.jsonl"))
        val events = listOf(
            QueuedEvent("upload_done", 5L, "0123456789ab", """{"duration_ms":1200}""", "tok"),
            QueuedEvent("app_open", 6L, null, "{}", null),
        )
        file.write(events)
        assertEquals(events, file.read())
    }

    @Test fun aDamagedLineDoesNotLoseTheOthers() {
        val f = File(tmp.root, "app_events.jsonl")
        f.writeText(QueuedEvent("app_open", 1L, null, "{}", null).toLine() + "\nnot json\n")
        assertEquals(1, EventFile(f).read().size)
        assertTrue(EventFile(File(tmp.root, "missing.jsonl")).read().isEmpty())
    }

    @Test fun requestBodyHasTheServerFormatAndNoLogin() {
        val batch = EventBatch("secret-token", listOf(QueuedEvent("rating_sent", 7L, "0123456789ab", """{"stars":4}""", "secret-token")))
        val body = eventsBody(batch, "1.1", "samsung SM-S911N", "Android 14")
        assertEquals("1.1", body.getValue("app_version").jsonPrimitive.content)
        val e = body.getValue("events").jsonArray[0].jsonObject
        assertEquals("rating_sent", e.getValue("name").jsonPrimitive.content)
        assertEquals(7L, e.getValue("at").jsonPrimitive.long)
        assertEquals("0123456789ab", e.getValue("job_id").jsonPrimitive.content)
        assertEquals(4, e.getValue("props").jsonObject.getValue("stars").jsonPrimitive.int)
        assertFalse(body.toString().contains("secret-token"))  // the login goes in the header only
    }

    @Test fun eventsWithoutAJobNumberOmitIt() {
        assertFalse(QueuedEvent("app_open", 1L, null, "{}", null).toJson().containsKey("job_id"))
    }

    @Test fun onlyAnswersThatWillNeverChangeDropABatch() {
        assertEquals(SendOutcome.SENT, outcomeOf(200))
        assertEquals(SendOutcome.DROP, outcomeOf(422))
        assertEquals(SendOutcome.DROP, outcomeOf(413))
        assertEquals(SendOutcome.KEEP, outcomeOf(null))   // offline
        assertEquals(SendOutcome.KEEP, outcomeOf(401))    // wrong key: fix the key, keep the data
        assertEquals(SendOutcome.KEEP, outcomeOf(404))    // server without /events yet
        assertEquals(SendOutcome.KEEP, outcomeOf(503))
    }

    private enum class Stage { TRANSCRIBE }

}
