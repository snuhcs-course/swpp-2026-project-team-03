package com.team3.rocky.server

import com.sun.net.httpserver.HttpServer
import io.ktor.client.request.forms.ChannelProvider
import io.ktor.utils.io.*
import java.io.IOException
import java.net.InetSocketAddress
import java.util.concurrent.atomic.AtomicInteger
import kotlinx.coroutines.*
import kotlin.test.*

class RockyTransferTest {
    private val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
    private val base get() = "http://127.0.0.1:${server.address.port}"

    @BeforeTest fun start() {
        server.createContext("/health") { it.sendResponseHeaders(200, -1); it.close() }
        server.start()
    }

    @AfterTest fun stop() = server.stop(0)

    @Test fun activeTransfersCanOutlastTheIdleTimeout() = runBlocking {
        val client = RockyClient(base, "", null, uploadIdleMs = 1000, downloadIdleMs = 1000)
        server.createContext("/jobs") {
            val data = it.requestBody.readBytes()
            it.sendResponseHeaders(if (data.size >= 8 * 16384) 201 else 400, -1)
            it.close()
        }
        val channel = ByteChannel()
        val upload = async {
            client.upload(emptyMap(), "song.wav", "song.wav", ChannelProvider { channel })
        }
        repeat(8) {
            channel.writeFully(ByteArray(16384))
            channel.flush()
            delay(200)
        }
        channel.flushAndClose()
        assertEquals(201, upload.await().code)

        server.createContext("/audio") { exchange ->
            exchange.sendResponseHeaders(200, 8)
            exchange.responseBody.use { out ->
                repeat(8) {
                    out.write(it)
                    out.flush()
                    if (it < 7) Thread.sleep(200)
                }
            }
        }
        var bytes = byteArrayOf()
        val result = client.stream("/audio") { bytes = it.toByteArray() }
        assertEquals(200, result.code)
        assertContentEquals(ByteArray(8) { it.toByte() }, bytes)
    }

    @Test fun stalledDownloadTimesOut() = runBlocking {
        server.createContext("/stalled") {
            it.sendResponseHeaders(200, 0)
            try { Thread.sleep(1800) } finally { it.close() }
        }
        val client = RockyClient(base, "", null, uploadIdleMs = 1000, downloadIdleMs = 500)
        assertFailsWith<IOException> { client.stream("/stalled") { it.toByteArray() } }
        Unit
    }

    @Test fun redirectsAreBoundedAndOnlyDeliverFinalBytesOnTheSameOrigin() = runBlocking {
        val client = RockyClient(base, "key", "token")
        val requests = AtomicInteger()
        fun redirect(path: String, location: String) {
            server.createContext(path) {
                requests.incrementAndGet()
                it.responseHeaders.add("Location", location)
                it.sendResponseHeaders(302, 1)
                it.responseBody.use { body -> body.write(42) }
            }
        }
        redirect("/start", "/step")
        redirect("/step", "$base/result")
        redirect("/loop", "/loop")
        redirect("/other", base.replace("127.0.0.1", "localhost") + "/result")
        server.createContext("/result") {
            val valid = it.requestHeaders.getFirst("X-Rocky-Key") == "key" &&
                it.requestHeaders.getFirst("Authorization") == "Bearer token"
            it.sendResponseHeaders(if (valid) 200 else 401, 3)
            it.responseBody.use { body -> body.write("pdf".toByteArray()) }
        }
        var calls = 0
        val result = client.stream("/start") {
            calls++
            assertEquals("pdf", it.toByteArray().decodeToString())
        }
        assertEquals(200, result.code)
        assertEquals(1, calls)
        assertEquals("pdf", client.json("GET", "/start", null).text)
        assertEquals(302, client.stream("/other") { fail("Cross-origin download") }.code)
        assertEquals(302, client.json("GET", "/other", null).code)
        requests.set(0)
        assertEquals(302, client.stream("/loop") { fail("Redirect body leaked") }.code)
        assertEquals(FrontGate.ATTEMPTS, requests.get())
    }
}
