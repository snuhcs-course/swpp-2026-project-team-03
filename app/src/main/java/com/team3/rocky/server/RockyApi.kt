// AI-generated with Claude Code, 2026-11-01
package com.team3.rocky.server

import android.content.Context
import com.team3.rocky.BuildConfig
import com.team3.rocky.auth.AuthRepository
import java.io.File
import java.io.IOException
import java.io.InputStream
import io.ktor.client.request.forms.ChannelProvider
import io.ktor.utils.io.jvm.javaio.copyTo
import io.ktor.utils.io.jvm.javaio.toByteReadChannel
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.*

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
 * ROCKY 서버(server/) HTTP 클라이언트. 공통 Ktor 클라이언트를 동기식 ScoreServer에 연결한다.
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
class RockyApi(private val baseUrl: String, private val apiKey: String, private val token: String? = null) : ScoreServer {
    private val client = RockyClient(baseUrl, apiKey, token)

    private fun Response.checked(ignoreMissing: Boolean = false): String {
        if (!ok && !(ignoreMissing && code == 404)) throw ApiException(code, "HTTP $code $text".trim())
        return text
    }

    private fun send(path: String, verb: String = "GET", body: JsonObject? = null, ignoreMissing: Boolean = false) =
        runBlocking { client.json(verb, path, body?.toString()).checked(ignoreMissing) }

    fun health(): Boolean = runCatching {
        runBlocking { client.request("GET", "/health", timeoutMs = 3000).status.value == 200 }
    }.getOrDefault(false)

    override fun upload(
        input: InputStream, fileName: String, title: String, requested: List<String>,
        original: List<String>, lineup: List<String>, mode: String, workId: Long?,
    ): String = runBlocking {
        val fields = buildMap {
            put("requested", requested.joinToString(","))
            put("original", original.joinToString(","))
            put("lineup", lineup.joinToString(","))
            put("mode", mode)
            put("title", title)
            workId?.let { put("work_id", it.toString()) }
        }
        val response = client.upload(fields, asciiFileName(fileName), fileName, ChannelProvider { input.toByteReadChannel() })
        if (FrontGate.isBounce(response.code)) throw IOException("Upload redirected (HTTP ${response.code})")
        ApiJson.jobId(response.checked())
    }

    override fun status(jobId: String) = ApiJson.status(send("/jobs/$jobId"))
    override fun cancel(jobId: String) = ApiJson.jobState(send("/jobs/$jobId/cancel", "POST"))
    override fun result(jobId: String) = ApiJson.result(send("/jobs/$jobId/result"))
    override fun retry(jobId: String) { send("/jobs/$jobId/retry", "POST") }

    override fun transpose(jobId: String, semitones: Int): JobResult {
        val path = "/jobs/$jobId/transpositions/$semitones"
        val initial = send(path, "POST")
        if ("state" !in Json.parseToJsonElement(initial).jsonObject) return ApiJson.result(initial)
        val deadline = System.nanoTime() + 600_000_000_000L
        while (System.nanoTime() < deadline) {
            Thread.sleep(1_500)
            val response = send(path)
            when (ApiJson.jobState(response)) {
                "complete" -> return ApiJson.result(response)
                "failed" -> throw IOException(Response(200, response).field("error") ?: "키 변경에 실패했어요")
            }
        }
        throw IOException("키 변경이 계속 진행 중이에요. 잠시 뒤 다시 시도해 주세요")
    }

    override fun downloadTransposed(jobId: String, semitones: Int, path: String, dest: File) =
        downloadPath("/jobs/$jobId/transpositions/$semitones/files/$path", dest)

    override fun download(jobId: String, path: String, dest: File) = downloadPath("/jobs/$jobId/files/$path", dest)

    private fun downloadPath(path: String, dest: File) {
        dest.parentFile?.mkdirs()
        val tmp = File(dest.path + ".part")
        try {
            runBlocking {
                client.stream(path) { channel -> tmp.outputStream().use { channel.copyTo(it) } }.checked()
            }
            if (!tmp.renameTo(dest)) throw IOException("could not save $dest")
        } finally {
            tmp.delete()
        }
    }

    fun rate(jobId: String, stars: Int, title: String, instruments: List<String>, token: String? = null, comment: String? = null) {
        val body = buildJsonObject {
            put("stars", stars)
            put("title", title)
            put("instruments", JsonArray(instruments.map(::JsonPrimitive)))
            comment?.let { put("comment", it) }
        }
        runBlocking {
            RockyClient(baseUrl, apiKey, token ?: this@RockyApi.token)
                .json("PUT", "/jobs/$jobId/rating", body.toString()).checked(true)
        }
    }

    fun reportBug(report: BugReport) {
        send("/bug-reports", "POST", buildJsonObject {
            put("what", report.what)
            put("steps", report.steps)
            put("contact", report.contact)
            put("screen", report.screen)
            put("app_version", report.appVersion)
            put("device", report.device)
            put("os", report.os)
            report.jobId?.let { put("job_id", it) }
        })
    }

    override fun delete(jobId: String) { send("/jobs/$jobId", "DELETE", ignoreMissing = true) }

    companion object {
        fun from(ctx: Context) = RockyApi(ServerSettings.url(ctx), ServerSettings.key(ctx), AuthRepository.token(ctx))

        private fun extension(name: String) = name.substringAfterLast('.', "").let { if (it.isEmpty()) "" else ".$it" }

        /**
         * filename에 넣을 영문 이름. "노래.mp3"처럼 이름이 한글뿐이면 글자를 빼면 ".mp3"만 남는데,
         * 서버는 이것을 확장자 없는 파일로 보고 거절한다. 그래서 이름 부분이 비면 song.mp3로 보낸다.
         */
        fun asciiFileName(fileName: String): String {
            val ext = extension(fileName).filter { it.code in 33..126 && it != '"' && it != '\\' && it != '/' }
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

    fun url(ctx: Context): String = prefs(ctx).getString("url", null)?.let(::normalize) ?: normalize(BuildConfig.ROCKY_SERVER_URL)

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
