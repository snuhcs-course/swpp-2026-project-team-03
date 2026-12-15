package com.team3.rocky.server

import com.team3.rocky.Work
import com.team3.rocky.auth.AuthProvider
import com.team3.rocky.auth.User
import com.team3.rocky.band.*
import kotlinx.serialization.json.*

fun parseObject(text: String) = Json.parseToJsonElement(text).jsonObject
fun parseArray(text: String) = Json.parseToJsonElement(text).jsonArray
fun List<String>.asJson() = JsonArray(map(::JsonPrimitive))
fun JsonObject.text(key: String) = getValue(key).jsonPrimitive.content
fun JsonObject.optional(key: String) = this[key]?.jsonPrimitive?.contentOrNull
fun JsonObject.number(key: String) = getValue(key).jsonPrimitive.long
fun JsonObject.flag(key: String) = this[key]?.jsonPrimitive?.booleanOrNull ?: false
fun JsonObject.strings(key: String) = (this[key] as? JsonArray)?.map { it.jsonPrimitive.content }.orEmpty()

object MemberJson {
    fun user(o: JsonObject) = User(
        id = o.number("id"), email = o.text("email"), nickname = o.text("nickname"),
        instruments = o.strings("instruments"),
        provider = AuthProvider.entries.firstOrNull { it.name == o.optional("provider") } ?: AuthProvider.EMAIL,
        createdAt = o.optional("created_at")?.toLongOrNull() ?: 0,
    )

    fun userBody(user: User) = buildJsonObject {
        put("id", user.id)
        put("email", user.email)
        put("nickname", user.nickname)
        put("instruments", user.instruments.asJson())
        put("provider", user.provider.name)
        put("created_at", user.createdAt)
    }

    fun work(o: JsonObject) = Work(
        id = o.number("work_id"), title = o.text("title"), instruments = o.strings("instruments"),
        date = o.optional("date").orEmpty(), original = o.strings("original"),
        unrecognized = o.strings("unrecognized"), personal = o.flag("personal"),
        jobId = o.optional("job_id")?.takeIf { it.isNotBlank() && it != "null" },
    )

    fun workBody(work: Work) = buildJsonObject {
        put("job_id", work.jobId)
        put("title", work.title)
        put("instruments", work.instruments.asJson())
        put("date", work.date)
        put("original", work.original.asJson())
        put("unrecognized", work.unrecognized.asJson())
        put("personal", work.personal)
    }

    fun band(o: JsonObject) = Band(o.number("id"), o.text("name"), o.text("invite_code"),
        o.number("owner_id"), o.number("created_at"))

    fun summaries(text: String) = parseArray(text).map { item ->
        val o = item.jsonObject
        BandSummary(band(o.getValue("band").jsonObject), o.number("member_count").toInt(),
            o.number("score_count").toInt(), o.text("my_instrument"))
    }

    fun detail(o: JsonObject) = BandDetail(
        band = band(o.getValue("band").jsonObject),
        members = o.getValue("members").jsonArray.map { item ->
            val m = item.jsonObject
            val parts = m.strings("instruments").ifEmpty { listOf(m.text("instrument")) }
            BandMember(m.number("user_id"), m.text("nickname"), parts.joinToString(","), m.flag("is_owner"),
                photoAt = m.optional("photo_at")?.toLongOrNull())
        },
        scores = o.getValue("scores").jsonArray.map { item ->
            val score = item.jsonObject
            SharedScore(score.number("id"), work(score).copy(jobId = null), score.number("shared_by"),
                score.text("shared_by_name"), score.number("shared_at"), score.optional("job_id")?.takeIf { it.isNotBlank() })
        },
    )
}
