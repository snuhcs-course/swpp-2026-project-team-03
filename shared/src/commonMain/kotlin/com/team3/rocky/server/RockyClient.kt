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

class RockyClient internal constructor(
    baseUrl: String,
    private val key: String,
    private val token: String?,
    private val uploadIdleMs: Long,
    private val downloadIdleMs: Long,
) {
    constructor(baseUrl: String, key: String, token: String?) :
        this(baseUrl, key, token, uploadIdleMs = 120_000, downloadIdleMs = 60_000)

    private val base = baseUrl.trim().trimEnd('/')

    private fun HttpRequestBuilder.configure(verb: String) {
        method = HttpMethod.parse(verb)
        if (key.isNotBlank()) header("X-Rocky-Key", key)
        if (!token.isNullOrBlank()) bearerAuth(token)
    }

    // Large transfers may take minutes. Limit inactivity, not total elapsed time.
    private fun HttpRequestBuilder.transfer(verb: String, idleMs: Long) {
        configure(verb)
        timeout { socketTimeoutMillis = idleMs }
    }

    private fun HttpResponse.redirectTarget(attempt: Int): String? {
        if (attempt >= FrontGate.ATTEMPTS || !FrontGate.isBounce(status.value)) return null
        val location = headers[HttpHeaders.Location]?.takeIf { it.isNotBlank() } ?: return null
        val current = call.request.url
        val next = runCatching { URLBuilder(current).takeFrom(location).build() }.getOrNull() ?: return null
        if (next.protocol != current.protocol || next.host != current.host || next.port != current.port ||
            next.user != null || next.password != null) return null
        return next.toString()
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
                configure(verb)
                timeout { requestTimeoutMillis = timeoutMs }
                if (payload != null) {
                    contentType(ContentType.parse(type))
                    setBody(payload)
                }
            }
            if (verb == "GET") {
                target = response.redirectTarget(attempt) ?: return response
            } else {
                if (!FrontGate.isBounce(response.status.value) || attempt >= FrontGate.ATTEMPTS) return response
                warm()
            }
            attempt++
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
            transfer("POST", uploadIdleMs)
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

    suspend fun stream(path: String, consume: suspend (ByteReadChannel) -> Unit): Response {
        var target = base + path
        var attempt = 1
        while (true) {
            // Leave execute before following a redirect so Ktor closes the intermediate body.
            val result = http.prepareGet(target) { transfer("GET", downloadIdleMs) }.execute { response ->
                val next = response.redirectTarget(attempt)
                val code = response.status.value
                when {
                    next != null -> {
                        target = next
                        null
                    }
                    code in 200..299 -> {
                        consume(response.bodyAsChannel())
                        Response(code, "")
                    }
                    else -> Response(code, response.bodyAsText())
                }
            }
            if (result != null) return result
            attempt++
        }
    }
}
