// AI-generated with Claude Code, 2026-10-31
package com.team3.rocky.progress

import com.team3.rocky.tr
import kotlinx.coroutines.flow.Flow
import kotlin.math.ceil
import kotlin.math.roundToInt

/**
 * 악보를 만드는 단계. weight는 전체 시간에서 차지하는 비율로, 서버 progress.py WEIGHTS와 같아야 한다.
 * 11/25 gpu22 실제 곡(밴드 합주용 약 5분) 기록: 분리 ~6%, 채보 ~50%, 박자 ~2%,
 * 마무리(TAB·MIDI-GPT·합치기·PDF/MP3) ~40%. 예전 값(마무리 10%)이면 마무리 시작에 99%가 되어 1분 넘게 머물렀다.
 */
enum class Stage(
    private val ko: String,
    private val en: String,
    private val koDesc: String,
    private val enDesc: String,
    val weight: Float,
) {
    // 사용자가 보는 이름이라 '음원 분리·채보' 같은 우리 쪽 용어 대신 하는 일을 그대로 적는다.
    SEPARATE("악기 소리 나누는 중", "Separating instruments", "곡에서 악기별 소리를 따로 꺼내고 있어요", "Pulling each instrument out of the song", 0.08f),
    TRANSCRIBE("악보로 옮기는 중", "Writing the notes", "악기마다 연주한 음을 악보에 적고 있어요", "Writing down what each instrument plays", 0.50f),
    BEATS("박자 맞추는 중", "Lining up the beat", "마디와 박자를 맞추고 있어요", "Matching bars and beats", 0.04f),
    ARRANGE("우리 밴드 악보 완성 중", "Finishing your band's scores", "우리 밴드에 없는 파트까지 채우고 있어요", "Filling in the parts your band needs", 0.38f);

    val title get() = tr(ko, en)
    val desc get() = tr(koDesc, enDesc)

    /** 1부터 세는 단계 번호 */
    val index get() = ordinal + 1
}

/**
 * 서버가 보내줄 진행 상태 한 건.
 * 채보 단계의 completed/total은 MuScriptor가 처리한 5초 구간 수다
 * (ml/pipeline/transcribe_with_progress.py가 쓰는 progress.jsonl과 같은 값).
 */
data class JobProgress(
    val stage: Stage,
    val completed: Int,
    val total: Int,
    /** 작업 전체가 끝날 때까지 남은 시간(초). 아직 모르면 null. */
    val etaSec: Int?,
    val done: Boolean = false,
) {
    val stageFraction: Float
        get() = if (done) 1f else if (total <= 0) 0f else (completed.toFloat() / total).coerceIn(0f, 1f)

    /** 0~1. 앞 단계들의 비율을 더하고, 지금 단계는 진행한 만큼만 더한다. */
    val overall: Float
        get() = if (done) 1f else Stage.entries
            .takeWhile { it != stage }
            .fold(0f) { acc, s -> acc + s.weight } + stage.weight * stageFraction

    /** 지금 단계가 끝나는 지점(0~1). 서버가 다음 단계를 알려주기 전에는 진행 막대가 이 앞에서 멈춘다. */
    val stageEnd: Float
        get() = Stage.entries.takeWhile { it != stage }.fold(0f) { acc, s -> acc + s.weight } + stage.weight
}

/** "약 1분 30초 남음"처럼 사람이 읽기 좋게. 짧게 끝나는 숫자 변화에 흔들리지 않도록 반올림한다. */
fun formatEta(sec: Int?): String = when {
    sec == null -> tr("남은 시간 계산 중", "Estimating time")
    sec <= 5 -> tr("곧 끝나요", "Almost done")
    sec < 60 -> tr("약 ${roundTo(sec, 5)}초 남음", "About ${roundTo(sec, 5)} sec left")
    else -> {
        val rounded = roundTo(sec, 10)
        val m = rounded / 60
        val s = rounded % 60
        if (s == 0) tr("약 ${m}분 남음", "About $m min left")
        else tr("약 ${m}분 ${s}초 남음", "About $m min $s sec left")
    }
}

private fun roundTo(value: Int, step: Int) = ((value.toFloat() / step).roundToInt() * step).coerceAtLeast(step)

/** 진행 상태를 받아오는 곳. 실제 구현은 서버의 GET /jobs/{id}를 2초마다 부르는 ServerProgress. */
interface ProgressSource {
    fun track(jobId: String): Flow<JobProgress>
}

object ProgressLabels {
    fun eta(seconds: Int) = formatEta(seconds)

    fun title(stage: String, state: String) = when (state) {
        "queued" -> tr("순서를 기다리는 중", "Waiting in queue")
        "complete" -> tr("악보가 완성됐어요", "Your scores are ready")
        else -> Stage.entries.firstOrNull { it.name == stage }?.title ?: state
    }
}
