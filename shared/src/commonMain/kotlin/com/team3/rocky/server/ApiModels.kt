// AI-generated with Claude Code, 2026-11-01
package com.team3.rocky.server

import com.team3.rocky.progress.JobProgress
import com.team3.rocky.progress.Stage
import kotlinx.serialization.json.*

/** GET /jobs/{id} 응답 (server/README.md 참고). */
data class JobStatus(
    val id: String,
    /** queued, running, publishing, cancelling, cancelled, complete, failed */
    val state: String,
    val stage: Stage,
    val completed: Int,
    val total: Int,
    val etaSec: Int?,
    val queuePosition: Int?,
    val error: String?,
    /** 기다리는 이유 등 서버가 보내는 짧은 안내 (예: "GPU 차례를 기다리는 중") */
    val note: String? = null,
    /**
     * 파이프라인이 입력을 거부했을 때만 있다 (state는 failed): too_short, silent, not_band_audio.
     * 이때 error는 사용자에게 바로 보여줄 수 있는 안내 문장이다.
     */
    val reason: String? = null,
    /**
     * 서버 처리 실패의 종류 (#25): pdf_network, timeout, no_agent, pipeline_error, upload_interrupted.
     * 옛 서버는 보내지 않는다 (null).
     */
    val errorCode: String? = null,
    /** 서버가 만든 사용자용 안내 (한국어). 앱은 errorCode로 직접 문장을 고르고, 모르는 코드일 때만 쓴다. */
    val message: String? = null,
    /** POST /jobs/{id}/retry로 같은 곡을 다시 돌릴 수 있는지. 옛 서버는 null. */
    val retryable: Boolean? = null,
    /** 다시 시도하기 전에 기다릴 시간(초). null이면 바로. */
    val retryAfterSec: Int? = null,
    /** 다시 시도하면 어디부터 하는지: "pdf"(악보 파일만, 1~2분) 또는 "gpu"(멈춘 단계부터). */
    val retryFrom: String? = null,
) {
    val isRejected get() = isFailed && reason != null

    val isDone get() = state == "complete"
    val isFailed get() = state == "failed"
    val isCancelled get() = state == "cancelled"

    fun toProgress() = JobProgress(stage, completed, total, etaSec, done = isDone)
}

/** 결과 파일 하나 묶음: PDF 악보, MIDI, 재생용 MP3. 경로는 서버의 작업 폴더 기준 상대 경로. */
/** [measures]: 서버가 악보를 그리면서 적어 둔 마디 위치 JSON (없으면 앱이 그림에서 마디선을 찾는다). */
data class ScorePart(
    val pdf: String, val midi: String?, val pages: Int?, val mp3: String? = null, val measures: String? = null,
)

/** GET /jobs/{id}/result 응답. */
data class JobResult(
    val id: String,
    val title: String,
    val fullBand: ScorePart,
    /** piano, guitar, bass, drums (+ AI가 기타를 하나 더 만들면 guitar_1, guitar_2) 중 결과에 있는 것 */
    val instruments: Map<String, ScorePart>,
    val originalParts: List<String>,
    /** 원곡에 없어서 MIDI-GPT가 새로 만든 악기 → 결과 화면에 'AI 생성' 표시 */
    val generatedParts: List<String>,
    /**
     * 사용자가 원곡에 있다고 골랐지만 원곡에서 소리가 거의 들리지 않은 악기 (파이프라인 manifest의 faint_parts).
     * 악보는 만들어지지만 음이 아주 적을 수 있어서 결과 화면에 ⚠️를 붙인다.
     */
    val faintParts: List<String> = emptyList(),
    /** 파이프라인이 원곡에서 들은 기타 대수 (0~2). 모르면 null. (지금 앱 화면에는 쓰지 않는다.) */
    val originalGuitars: Int? = null,
    /**
     * 파이프라인이 실제로 만든 기타 수가 요청과 다를 때만 값이 있다. 지금은 원곡에 기타가 없다고 들었는데
     * 우리 밴드가 기타 2대일 때 1 (기타는 1대만 새로 만든다).
     */
    val guitarsDelivered: Int? = null,
    /**
     * 듣기용 MP3를 서버가 지우는 시각(밀리초). 완성 후 24시간 (베타 저장 공간). 이 뒤에는 결과에 MP3가 없고
     * 앱도 재생 바를 숨긴다. 악보와 MIDI는 계속 남는다. 예전 서버는 보내지 않는다(null).
     */
    val audioExpiresAt: Long? = null,
)

object ApiJson {
    fun status(text: String): JobStatus {
        val o = Json.parseToJsonElement(text).jsonObject
        return JobStatus(
            id = o.getString("id"),
            state = o.getString("state"),
            stage = Stage.entries.firstOrNull { it.name == o.optString("stage") } ?: Stage.SEPARATE,
            completed = o.optInt("completed", 0),
            total = o.optInt("total", 0),
            etaSec = o.intOrNull("eta_sec"),
            queuePosition = o.intOrNull("queue_position"),
            error = o.stringOrNull("error"),
            note = o.stringOrNull("note"),
            reason = o.stringOrNull("reason"),
            errorCode = o.stringOrNull("error_code"),
            message = o.stringOrNull("message"),
            retryable = o["retryable"]?.jsonPrimitive?.booleanOrNull,
            retryAfterSec = o.intOrNull("retry_after_sec"),
            retryFrom = o.stringOrNull("retry_from"),
        )
    }

    fun result(text: String): JobResult {
        val o = Json.parseToJsonElement(text).jsonObject
        val inst = o.getJSONObject("instruments")
        return JobResult(
            id = o.getString("id"),
            title = o.optString("title"),
            fullBand = part(o.getJSONObject("full_band")),
            instruments = inst.keys.associateWith { part(inst.getJSONObject(it)) },
            originalParts = o.strings("original_parts"),
            generatedParts = o.strings("generated_parts"),
            faintParts = o.strings("faint_parts"),
            originalGuitars = o.intOrNull("original_guitars"),
            guitarsDelivered = o.intOrNull("guitars_delivered"),
            audioExpiresAt = o["audio_expires_at"]?.jsonPrimitive?.doubleOrNull?.let { (it * 1000).toLong() },
        )
    }

    fun jobId(text: String): String = Json.parseToJsonElement(text).jsonObject.getString("id")
    fun jobState(text: String): String = Json.parseToJsonElement(text).jsonObject.getString("state")

    private fun part(o: JsonObject) =
        ScorePart(o.getString("pdf"), o.stringOrNull("midi"), o.intOrNull("pages"), o.stringOrNull("mp3"),
            o.stringOrNull("measures"))

    private fun JsonObject.getString(key: String) = getValue(key).jsonPrimitive.content
    private fun JsonObject.optString(key: String) = stringOrNull(key).orEmpty()
    private fun JsonObject.getJSONObject(key: String) = getValue(key).jsonObject
    private fun JsonObject.optInt(key: String, fallback: Int) = intOrNull(key) ?: fallback
    private fun JsonObject.intOrNull(key: String) = this[key]?.jsonPrimitive?.intOrNull
    private fun JsonObject.stringOrNull(key: String) = this[key]?.jsonPrimitive?.contentOrNull
    private fun JsonObject.strings(key: String) =
        (this[key] as? JsonArray)?.map { it.jsonPrimitive.content }.orEmpty()
}
