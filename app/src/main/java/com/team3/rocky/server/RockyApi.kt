// AI-generated with Claude Code, 2026-11-01
package com.team3.rocky.server

import android.content.Context
import com.team3.rocky.BuildConfig
import com.team3.rocky.auth.AuthRepository
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.util.UUID
import org.json.JSONObject

/** 서버가 2xx가 아닌 응답을 보냈을 때. code는 HTTP 상태 코드. */
class ApiException(val code: Int, message: String) : IOException(message)

/** 앱이 쓰는 서버 기능. 테스트에서는 가짜 구현으로 바꾼다. */
interface ScoreServer {
    /**
     * 음원을 올리고 작업 번호를 받는다.
     * @param requested 우리 밴드 구성 (piano·guitar·bass·drums, 기타 2대여도 guitar 하나) → unified.py --requested
     * @param original 사용자가 고른 원곡 구성. 모르면 빈 목록 (서버가 채보 결과로 판단)
     * @param lineup 앱의 밴드 구성 그대로 (guitar2 포함). 서버는 기록만 한다
     * @param mode "band"(밴드 합주용) 또는 "personal"(개인 연습용: 악기 한 종류, 기타는 2대까지. 밴드에 공유 안 됨)
     */
    fun upload(
        input: InputStream, fileName: String, title: String, requested: List<String>,
        original: List<String> = emptyList(), lineup: List<String> = requested, mode: String = "band",
        /** 이 폰 보관함의 악보 번호. 서버가 완성된 곡을 이 번호로 보관함에 저장한다 (앱이 꺼져 있어도). */
        workId: Long? = null,
    ): String
    fun status(jobId: String): JobStatus
    /** Returns the server state: cancelling, cancelled, or already complete. */
    fun cancel(jobId: String): String
    fun result(jobId: String): JobResult
    fun download(jobId: String, path: String, dest: File)
    /** Re-render a completed score at an absolute offset from its original key. */
    fun transpose(jobId: String, semitones: Int): JobResult =
        throw UnsupportedOperationException("key change is unavailable")
    fun downloadTransposed(jobId: String, semitones: Int, path: String, dest: File): Unit =
        throw UnsupportedOperationException("key change is unavailable")
    /**
     * 실패한 곡을 같은 작업 번호로 다시 돌린다 (POST /jobs/{id}/retry). 음원을 다시 올리지 않는다.
     * 409: 다시 시도할 수 없는 실패, 410: 서버에 올린 음원이 없어서 처음부터 다시 올려야 함 (ApiException).
     */
    fun retry(jobId: String): Unit = throw UnsupportedOperationException("retry is unavailable")
    /** 서버에 남은 작업과 결과 파일을 지운다. 이미 없으면 그대로 성공으로 본다. */
    fun delete(jobId: String)
}

/**
 * ROCKY 서버(server/) HTTP 클라이언트. 외부 라이브러리 없이 HttpURLConnection만 쓴다.
 * 모든 함수는 네트워크를 쓰므로 Dispatchers.IO에서 부를 것.
 */
/** 문제 신고 한 건. [screen]은 어디서 보냈는지(result·account), [jobId]는 악보 화면에서 보낸 경우 그 곡. */
data class BugReport(
    val what: String,
    val steps: String = "",
    val contact: String = "",
    val screen: String = "",
    val jobId: String? = null,
    val appVersion: String = "",
    val device: String = "",
    val os: String = "",
)

/**
 * @param token 로그인 토큰. 있으면 곡을 올릴 때 같이 보내서 서버가 누가 올린 곡인지 기록한다
 *   (베타 I1, 내 곡만 내 보관함에 넣을 수 있음). 없으면 주인 없이 올라간다.
 */
class RockyApi(baseUrl: String, private val apiKey: String, private val token: String? = null) : ScoreServer {
    private val base = baseUrl.trim().trimEnd('/')

    private fun open(path: String, method: String = "GET", readTimeoutMs: Int = 30_000): HttpURLConnection =
        (URL(base + path).openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = 10_000
            readTimeout = readTimeoutMs
            // GET은 공개 입구의 302를 따라가면 통과된다. 본문이 있는 요청은 FrontGate로 직접 다시 보낸다.
            instanceFollowRedirects = method == "GET"
            if (apiKey.isNotBlank()) setRequestProperty("X-Rocky-Key", apiKey)
        }

    /**
     * 요청을 보내고 응답 코드까지 받은 연결을 돌려준다. 공개 입구가 돌려보내면(302·307 등)
     * 연결을 통과시킨 뒤 같은 요청을 다시 보낸다 ([FrontGate]). [write]는 보낼 때마다 다시 불린다.
     */
    private fun send(
        path: String, method: String = "GET", readTimeoutMs: Int = 30_000,
        write: (HttpURLConnection) -> Unit = {},
    ): HttpURLConnection {
        var attempt = 1
        while (true) {
            val c = open(path, method, readTimeoutMs)
            write(c)
            if (!FrontGate.isBounce(c.responseCode) || attempt >= FrontGate.ATTEMPTS) return c
            FrontGate.drain(c)
            FrontGate.warm(base, apiKey)
            attempt++
        }
    }

    private fun HttpURLConnection.body(): String {
        val code = responseCode
        if (code !in 200..299) {
            val detail = errorStream?.bufferedReader()?.use { it.readText() }.orEmpty()
            disconnect()
            throw ApiException(code, "HTTP $code $detail".trim())
        }
        return inputStream.bufferedReader().use { it.readText() }.also { disconnect() }
    }

    fun health(): Boolean = try {
        open("/health").apply { connectTimeout = 3_000; readTimeout = 3_000 }.body().contains("ok")
    } catch (e: Exception) {
        false
    }

    override fun upload(
        input: InputStream, fileName: String, title: String, requested: List<String>,
        original: List<String>, lineup: List<String>, mode: String, workId: Long?,
    ): String {
        val boundary = "rocky-" + UUID.randomUUID()
        // 음원은 한 번만 읽을 수 있어서 돌려보내기를 받은 뒤 다시 보낼 수 없다. 먼저 연결을 통과시켜 둔다.
        FrontGate.warm(base, apiKey)
        val c = open("/jobs", "POST", readTimeoutMs = 120_000)
        if (!token.isNullOrBlank()) c.setRequestProperty("Authorization", "Bearer $token")
        c.doOutput = true
        c.setChunkedStreamingMode(64 * 1024)
        c.setRequestProperty("Content-Type", "multipart/form-data; boundary=$boundary")
        c.outputStream.use { out ->
            fun text(s: String) = out.write(s.toByteArray(Charsets.UTF_8))
            fun field(name: String, value: String) {
                text("--$boundary\r\nContent-Disposition: form-data; name=\"$name\"\r\n\r\n$value\r\n")
            }
            field("requested", requested.joinToString(","))
            field("original", original.joinToString(","))
            field("lineup", lineup.joinToString(","))
            field("mode", mode)
            field("title", title)
            if (workId != null) field("work_id", workId.toString())
            // 한글 파일 이름도 깨지지 않게 filename*(RFC 5987)도 같이 보낸다.
            val ascii = asciiFileName(fileName)
            text("--$boundary\r\nContent-Disposition: form-data; name=\"file\"; filename=\"$ascii\"; " +
                "filename*=UTF-8''${URLEncoder.encode(fileName, "UTF-8").replace("+", "%20")}\r\n" +
                "Content-Type: application/octet-stream\r\n\r\n")
            input.copyTo(out, 64 * 1024)
            text("\r\n--$boundary--\r\n")
        }
        if (FrontGate.isBounce(c.responseCode)) {
            FrontGate.drain(c)
            // 연결 문제로 다룬다: 앱의 '다시 시도'가 파일을 처음부터 다시 올린다.
            throw IOException("public entrance redirected the upload (HTTP ${c.responseCode}); try again")
        }
        return ApiJson.jobId(c.body())
    }

    override fun status(jobId: String): JobStatus = ApiJson.status(open("/jobs/$jobId").body())

    override fun cancel(jobId: String): String = ApiJson.jobState(send("/jobs/$jobId/cancel", "POST").body())

    override fun result(jobId: String): JobResult = ApiJson.result(open("/jobs/$jobId/result").body())

    override fun retry(jobId: String) {
        send("/jobs/$jobId/retry", "POST").body()
    }

    override fun transpose(jobId: String, semitones: Int): JobResult {
        val path = "/jobs/$jobId/transpositions/$semitones"
        val initial = send(path, "POST").body()
        if (!JSONObject(initial).has("state")) return ApiJson.result(initial) // cached result
        val deadline = System.nanoTime() + 600_000_000_000L
        while (System.nanoTime() < deadline) {
            Thread.sleep(1_500)
            val response = open(path).body()
            when (ApiJson.jobState(response)) {
                "complete" -> return ApiJson.result(response)
                "failed" -> throw IOException(JSONObject(response).optString("error", "키 변경에 실패했어요"))
            }
        }
        throw IOException("키 변경이 계속 진행 중이에요. 잠시 뒤 다시 시도해 주세요")
    }

    override fun downloadTransposed(jobId: String, semitones: Int, path: String, dest: File) =
        downloadPath("/jobs/$jobId/transpositions/$semitones/files/$path", dest)

    override fun download(jobId: String, path: String, dest: File) {
        downloadPath("/jobs/$jobId/files/$path", dest)
    }

    private fun downloadPath(path: String, dest: File) {
        val c = open(path, readTimeoutMs = 60_000)
        if (c.responseCode !in 200..299) c.body()  // throws ApiException
        dest.parentFile?.mkdirs()
        val tmp = File(dest.path + ".part")
        c.inputStream.use { input -> tmp.outputStream().use { input.copyTo(it) } }
        c.disconnect()
        if (!tmp.renameTo(dest)) throw IOException("could not save $dest")
    }

    /**
     * 악보 별점(1~5)을 보낸다. 로그인했으면 [token]으로 누가 매겼는지 남긴다 (한 사람이 다시 매기면 바뀐다).
     * 서버에서 곡이 이미 지워졌으면(404) 보낼 곳이 없으므로 그냥 끝낸다.
     */
    fun rate(jobId: String, stars: Int, title: String, instruments: List<String>, token: String? = null, comment: String? = null) {
        val body = org.json.JSONObject().put("stars", stars).put("title", title)
            .put("instruments", org.json.JSONArray(instruments))
            .apply { if (comment != null) put("comment", comment) }.toString()
        val c = send("/jobs/$jobId/rating", "PUT") { conn ->
            conn.doOutput = true
            conn.setRequestProperty("Content-Type", "application/json; charset=utf-8")
            if (!token.isNullOrBlank()) conn.setRequestProperty("Authorization", "Bearer $token")
            conn.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
        }
        if (c.responseCode == 404) c.disconnect() else c.body()
    }

    /**
     * 문제 신고(⋮ 메뉴 '문제 신고하기', 베타 I10). 로그인 토큰이 있으면 누가 보냈는지 같이 남는다.
     * 서버가 거절하거나 연결이 안 되면 IOException.
     */
    fun reportBug(report: BugReport) {
        val body = org.json.JSONObject()
            .put("what", report.what).put("steps", report.steps).put("contact", report.contact)
            .put("screen", report.screen).put("app_version", report.appVersion)
            .put("device", report.device).put("os", report.os)
            .apply { if (report.jobId != null) put("job_id", report.jobId) }.toString()
        val c = send("/bug-reports", "POST") { conn ->
            conn.doOutput = true
            conn.setRequestProperty("Content-Type", "application/json; charset=utf-8")
            if (!token.isNullOrBlank()) conn.setRequestProperty("Authorization", "Bearer $token")
            conn.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
        }
        c.body()
    }

    override fun delete(jobId: String) {
        val c = send("/jobs/$jobId", "DELETE")
        if (c.responseCode == 404) c.disconnect() else c.body()  // 404 = 이미 지워짐
    }

    companion object {
        fun from(ctx: Context) = RockyApi(ServerSettings.url(ctx), ServerSettings.key(ctx), AuthRepository.token(ctx))

        private fun extension(name: String) = name.substringAfterLast('.', "").let { if (it.isEmpty()) "" else ".$it" }

        /**
         * filename에 넣을 영문 이름. "노래.mp3"처럼 이름이 한글뿐이면 글자를 빼면 ".mp3"만 남는데,
         * 서버는 이것을 확장자 없는 파일로 보고 거절한다. 그래서 이름 부분이 비면 song.mp3로 보낸다.
         */
        fun asciiFileName(fileName: String): String {
            val ext = extension(fileName).filter { it.code in 33..126 && it != '"' }
            val stem = fileName.removeSuffix(extension(fileName))
                .filter { it.code in 32..126 && it != '"' && it != '\\' && it != '/' }.trim().trim('.')
            return stem.ifBlank { "song" } + ext
        }
    }
}

/**
 * 서버 주소와 키. 기본값은 빌드할 때 rocky.serverUrl / rocky.apiKey(없으면 http://localhost:8000, 키 없음)이고,
 * 앱의 '서버 설정'에서 바꾸면 그 값이 우선한다.
 * localhost:8000은 폰을 노트북에 연결하고 `adb reverse tcp:8000 tcp:8000`을 했을 때 노트북의 8000번이다.
 */
object ServerSettings {
    private const val PREF = "rocky_server"

    private fun prefs(ctx: Context) = ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE)

    fun url(ctx: Context): String = prefs(ctx).getString("url", null)?.let(::normalize) ?: BuildConfig.ROCKY_SERVER_URL

    /** 이 컴퓨터 안(에뮬레이터·adb reverse)에서만 쓰는 주소. 이런 곳만 http를 허용한다 (network_security_config). */
    private val LOCAL_HOSTS = setOf("localhost", "127.0.0.1", "10.0.2.2")

    /**
     * 공개 주소는 https만 열려 있다 (PR #49, 앱은 http를 막음). 예전에 '서버 설정'에 저장한
     * `http://team3…` 같은 주소는 https로 바꿔 쓴다. 그대로 두면 '연결 확인'이 늘 '연결할 수 없어요'가 된다 (2차 UAT).
     */
    fun normalize(url: String): String {
        val u = url.trim().trimEnd('/')
        if (!u.startsWith("http://", ignoreCase = true)) return u
        val host = u.substring(7).substringBefore('/').substringBefore(':').lowercase()
        return if (host in LOCAL_HOSTS) u else "https://" + u.substring(7)
    }

    /** 저장한 키가 비어 있으면 빌드에 넣은 키를 쓴다 (예전에 키 없이 저장한 설정 때문에 막히지 않게). */
    fun key(ctx: Context): String = prefs(ctx).getString("key", null)?.takeIf { it.isNotBlank() } ?: BuildConfig.ROCKY_API_KEY

    fun isConfigured(ctx: Context) = url(ctx).isNotBlank()

    fun save(ctx: Context, url: String, key: String) {
        prefs(ctx).edit().putString("url", normalize(url)).putString("key", key.trim()).apply()
    }
}
