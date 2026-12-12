package com.team3.rocky.server

import io.ktor.client.*
import io.ktor.client.plugins.*
import io.ktor.client.request.*
import io.ktor.client.request.forms.*
import io.ktor.client.statement.*
import io.ktor.http.*
import io.ktor.http.content.OutgoingContent
import kotlin.random.Random
import io.ktor.utils.io.*
import kotlinx.coroutines.CancellationException
import kotlinx.serialization.json.*

private val http by lazy {
    HttpClient {
        followRedirects = false
        install(HttpTimeout) { connectTimeoutMillis = 10_000 }
    }
}

class Response(val code: Int, val text: String) {
    val ok get() = code in 200..299
    private val error by lazy { runCatching { Json.parseToJsonElement(text).jsonObject }.getOrNull() }
    fun field(name: String) = (error?.get(name) as? JsonPrimitive)?.contentOrNull
}

object FrontGate {
    const val ATTEMPTS = 3
    fun isBounce(code: Int) = code in listOf(301, 302, 303, 307, 308)
}

class RockyClient(baseUrl: String, private val key: String, private val token: String?) {
    private val base = baseUrl.trim().trimEnd('/')

    private fun HttpRequestBuilder.configure(verb: String, timeoutMs: Long) {
        method = HttpMethod.parse(verb)
        timeout { requestTimeoutMillis = timeoutMs }
        if (key.isNotBlank()) header("X-Rocky-Key", key)
        if (!token.isNullOrBlank()) bearerAuth(token)
    }

    private suspend fun warm() {
        try {
            request("GET", "/health", timeoutMs = 5000)
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            // A failed probe does not establish whether the actual request can succeed.
        }
    }

    // Only replay repeatable bodies. Never forward the API key to a different origin.
    suspend fun request(
        verb: String, path: String, payload: ByteArray? = null, type: String = "application/json",
        timeoutMs: Long = 30_000,
    ): HttpResponse {
        var target = base + path
        var attempt = 1
        while (true) {
            val response = http.request(target) {
                configure(verb, timeoutMs)
                if (payload != null) {
                    contentType(ContentType.parse(type))
                    setBody(payload)
                }
            }
            if (!FrontGate.isBounce(response.status.value) || attempt++ >= FrontGate.ATTEMPTS) return response
            if (verb == "GET") {
                val location = response.headers[HttpHeaders.Location] ?: return response
                val origin = Url(base)
                val next = if (location.startsWith("/")) origin.protocolWithAuthority + location else location
                if (!next.startsWith(origin.protocolWithAuthority + "/")) return response
                target = next
            } else warm()
        }
    }

    @Throws(Exception::class)
    suspend fun json(verb: String, path: String, body: String?): Response {
        val response = request(verb, path, body?.encodeToByteArray())
        return Response(response.status.value, response.bodyAsText())
    }

    suspend fun upload(fields: Map<String, String>, filename: String, originalName: String, source: ChannelProvider): Response {
        warm()
        val response = http.post("$base/jobs") {
            configure("POST", 120_000)
            // Preserve the existing multipart wire format, including the Unicode filename.
            val boundary = "rocky-" + Random.nextBytes(24).joinToString("") { (it.toInt() and 255).toString(16) }
            setBody(object : OutgoingContent.WriteChannelContent() {
                override val contentType = ContentType.MultiPart.FormData.withParameter("boundary", boundary)

                override suspend fun writeTo(channel: ByteWriteChannel) {
                    for ((name, value) in fields) {
                        channel.writeStringUtf8("--$boundary\r\nContent-Disposition: form-data; name=\"$name\"\r\n\r\n$value\r\n")
                    }
                    channel.writeStringUtf8("--$boundary\r\nContent-Disposition: form-data; name=\"file\"; " +
                        "filename=\"$filename\"; filename*=UTF-8''${originalName.encodeURLParameter()}\r\n" +
                        "Content-Type: application/octet-stream\r\n\r\n")
                    source.block().copyTo(channel)
                    channel.writeStringUtf8("\r\n--$boundary--\r\n")
                }
            })
        }
        return Response(response.status.value, response.bodyAsText())
    }

    suspend fun stream(path: String, consume: suspend (ByteReadChannel) -> Unit): Response =
        http.prepareGet(base + path) { configure("GET", 60_000) }.execute { response ->
            val code = response.status.value
            if (code in 200..299) {
                consume(response.bodyAsChannel())
                Response(code, "")
            } else Response(code, response.bodyAsText())
        }
}
