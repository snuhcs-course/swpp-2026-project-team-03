package com.team3.rocky.progress

import com.team3.rocky.UploadHistory
import com.team3.rocky.WorkStore
import android.content.Context
import android.net.Uri
import android.widget.Toast
import android.net.ConnectivityManager
import android.net.Network
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.team3.rocky.Demo
import com.team3.rocky.Lang
import com.team3.rocky.AppSettings
import com.team3.rocky.Work
import com.team3.rocky.tr
import com.team3.rocky.server.ApiException
import com.team3.rocky.server.JobFailedException
import com.team3.rocky.server.JobCancelledException
import com.team3.rocky.server.RockyApi
import com.team3.rocky.server.ScoreServer
import com.team3.rocky.server.ScoreStore
import com.team3.rocky.server.ServerCleanup
import com.team3.rocky.server.ServerProgress
import com.team3.rocky.server.ServerSettings
import com.team3.rocky.telemetry.AppEvents
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import java.io.IOException
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** 사용자가 고른 음원 파일. */
data class AudioFile(val uri: Uri, val fileName: String)

/** 백그라운드에서 만들고 있는 악보 한 곡. */
class ScoreJob(
    val id: Long,
    val title: String,
    val lineup: List<String>,
    original: List<String>,
    val audio: AudioFile,
    /** 개인 연습용 (내가 연주할 악기만). false면 밴드 합주용. */
    val personal: Boolean = false,
) {
    var progress by mutableStateOf<JobProgress?>(null)
        internal set
    /** 결과 화면에서 보관함에 저장했는지 */
    var saved by mutableStateOf(false)
    /** 실패했을 때 사용자에게 보여줄 이유. null이면 실패 아님 */
    var error by mutableStateOf<String?>(null)
        internal set
    /** 서버 결과를 받은 뒤에는 서버가 판단한 원곡 구성으로 바뀐다 (AI 생성 표시가 정확해진다). */
    var original by mutableStateOf(original)
        internal set
    /** 업로드 중 같은 진행률이 없는 단계 안내 */
    var phase by mutableStateOf<String?>(null)
    /** 원곡에 기타가 없어서 기타 2대를 골랐어도 1대만 만들었다 (보관함에는 기타 1대 곡으로 저장). */
    var oneGuitarOnly by mutableStateOf(false)
        internal set
    /** 서버에서 차례를 기다리는 중. 이때는 진행률을 올리지 않고 0% '대기 중'으로 보여준다. */
    var queued by mutableStateOf(false)
        internal set
    var cancelling by mutableStateOf(false)
        internal set
    var cancelError by mutableStateOf<String?>(null)
        internal set
    /** 서버가 입력을 거부했는지 (밴드 곡이 아님 등). 다시 시도해도 같은 결과라 '다시 시도'를 보여주지 않는다. */
    var rejected by mutableStateOf(false)
        internal set
    /**
     * 실패했을 때 이 곡 그대로 '다시 시도'할 수 있는지. false면 목록에서 빠지고 '새로 만들기'(밴드 구성·곡 올리기부터)만 남는다.
     */
    var retryable by mutableStateOf(false)
        internal set
    /** '다시 시도'를 누를 수 있게 되는 시각 (System.currentTimeMillis). 서버가 기다리라고 하면(PDF 준비 실패 60초) 그만큼 뒤. */
    var retryAt by mutableStateOf(0L)
        internal set
    /** 서버에서 처리하다 실패했는지. 그러면 다시 시도할 때 POST /jobs/{id}/retry로 같은 곡을 다시 돌린다. */
    internal var serverFailed = false
    @Volatile internal var cancelRequested = false
    /**
     * 원곡 구성으로 보낸 것. 보통은 비어 있고(모델이 판단), '기타 대수 바꿔서 다시 만들기'일 때만
     * 모델이 찾은 원곡 악기 + 사용자가 고른 기타 대수가 들어 있다. ⚠️ 판단에 쓴다.
     */
    val claimed: List<String> = original
    /** 원곡에 있다고 보냈지만 원곡에서 소리가 거의 들리지 않은 파트 (⚠️) */
    var unrecognized by mutableStateOf<List<String>>(emptyList())
        internal set
    /** 서버 작업 번호. 업로드가 끝나면 생긴다 */
    @Volatile internal var serverId: String? = null
    internal var runner: Job? = null
    /** 화면의 진행 막대. 서버 값이 뛰더라도 일정하게 올라가도록 따로 둔다 */
    val bar = SmoothProgress()
    /**
     * 화면에 보여줄 진행률(0~1). 화면이 보이든 말든 [ScoreJobs]가 0.1초마다 올린다
     * (2차 UAT: 다른 탭에 있다 돌아와야 오르던 문제). 대기 중이면 0, 멈추거나 실패하면 그 자리에 선다.
     */
    var shown by mutableFloatStateOf(0f)
        internal set
    /** 인터넷이 끊겨서 취소된 곡. '진행 상태'에 이유와 '홈에서 다시 만들기'를 남긴다 (다시 시도 없음). */
    var offline by mutableStateOf(false)
        internal set
    internal var ticker: Job? = null
    /** 완성된 때(밀리초). '진행 상태' 목록에는 완성 후 24시간만 남는다 (듣기 기간과 같게). */
    var doneAt: Long? = null
        internal set

    val done get() = progress?.done == true
    val failed get() = error != null

    /** 완성되면 결과 화면에서 쓰는 작업 정보 (id가 같아서 저장 여부·서버 결과 파일을 맞출 수 있다). */
    fun toWork() = Work(
        id = id, title = title, instruments = ScoreJobs.savedInstruments(lineup, oneGuitarOnly),
        date = SimpleDateFormat("yyyy.MM.dd HH:mm", Locale.KOREA).format(Date(id)),
        original = original,
        unrecognized = unrecognized,
        personal = personal,
        audio = audio.uri.toString(),
        jobId = serverId,
    )
}

/**
 * 악보 만들기 작업 목록. 화면을 옮겨 다녀도 계속 돌아가도록 화면 밖(앱 전체)에서 관리한다.
 * 고른 곡을 ROCKY 서버에서 만든다(업로드 → 진행 상태 → 결과 받기). 앱을 완전히 끄면 목록은 사라진다.
 */
object ScoreJobs {
    val jobs = mutableStateListOf<ScoreJob>()
    /** 테스트에서 가짜 서버로 바꿀 수 있게 */
    var serverFactory: (Context) -> ScoreServer = { RockyApi.from(it) }
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    /** 앱 화면이 보이는 중인지 (MainActivity가 알려 준다). 안 보일 때 멈추면 휴대폰 알림을 보낸다. */
    @Volatile var appVisible = false
        set(v) { if (!v) lastHiddenAt = System.currentTimeMillis(); field = v }
    /** 앱이 마지막으로 백그라운드로 간 때 (ms). 백그라운드에서 시작된 연결 오류를 가리는 데 쓴다. */
    @Volatile var lastHiddenAt = 0L

    /**
     * 방금 실패한 곡. 앱 안에서 팝업으로 한 번 알리고, 닫으면 null로 돌린다.
     * 다시 시도할 수 없는 곡은 이미 목록에서 빠졌고, 팝업에서 '새로 만들기'를 누를 수 있다.
     */
    var stopped by mutableStateOf<ScoreJob?>(null)

    val runningCount get() = jobs.count { !it.done && !it.failed }

    fun start(
        ctx: Context, title: String, lineup: List<String>, original: List<String>, audio: AudioFile,
        personal: Boolean = false,
    ): ScoreJob {
        val job = ScoreJob(System.currentTimeMillis(), title, lineup, original, audio, personal)
        jobs.add(0, job)
        launch(ctx.applicationContext, job)
        return job
    }

    /**
     * 실패한 작업을 이 곡 그대로 다시 시도한다 ([ScoreJob.retryable]일 때만).
     * - 서버에서 처리하다 실패했으면 같은 작업 번호로 다시 돌린다 (POST /jobs/{id}/retry, 음원을 다시 올리지 않음).
     *   서버가 끝난 단계는 건너뛰고 멈춘 단계부터 (채보가 끝났으면 PDF만) 다시 한다.
     * - (인터넷이 끊긴 곡은 다시 시도하지 않고 취소한다: [dropOffline].)
     */
    fun retry(ctx: Context, job: ScoreJob, now: Long = System.currentTimeMillis()) {
        if (!job.retryable || now < job.retryAt) return
        AppEvents.log("retry_tapped", job.serverId)
        job.runner?.cancel()
        val onServer = job.serverFailed && job.serverId != null
        job.error = null
        job.rejected = false
        job.serverFailed = false
        if (stopped === job) stopped = null
        JobNotifier.clear(ctx.applicationContext, job)
        // 아직 서버에 올라가지 않은 곡이면 진행 막대도 0%부터 다시 시작한다.
        if (job.serverId == null) { job.progress = null; job.bar.reset(); job.shown = 0f }
        launch(ctx.applicationContext, job, retryOnServer = onServer)
    }

    /** 진행 막대를 화면과 따로 0.1초마다 올린다. 끝나거나 멈추면 그만둔다. */
    private fun tick(job: ScoreJob) {
        if (job.ticker?.isActive == true) return
        job.ticker = scope.launch {
            var last = System.nanoTime()
            while (job in jobs && !job.failed && !job.done) {
                val now = System.nanoTime()
                job.shown = if (job.queued) 0f else job.bar.step(job.progress, (now - last) / 1_000_000_000f)
                last = now
                delay(100)
            }
            if (job.done) job.shown = 1f
        }
    }

    private fun launch(app: Context, job: ScoreJob, retryOnServer: Boolean = false) {
        if (job !in jobs) return
        tick(job)
        job.runner = scope.launch {
            try {
                if (retryOnServer) {
                    job.phase = tr("다시 시도하는 중", "Retrying")
                    withContext(Dispatchers.IO) { serverFactory(app).retry(job.serverId!!) }
                }
                // 백그라운드에서 끊긴 것은 앱으로 돌아온 뒤 이어서 한다 (완성 후 결과 받기 포함, PR #93 리뷰).
                retryWhenBackOnScreen({ appVisible }, { job.serverId != null }, { lastHiddenAt }) { runOnServer(app, job, job.audio) }
                // 그사이 사용자가 지운 곡이면 알리지 않는다. 앱을 안 보고 있으면 휴대폰 알림으로.
                if (job in jobs) {
                    // 완성되면 바로 보관함에 저장한다 (팀 결정: 따로 '저장'을 누르지 않아도 남게).
                    if (!job.saved) { WorkStore.add(app, job.toWork()); job.saved = true }
                    if (appVisible) Toast.makeText(
                        app, tr("'${job.title}' 악보가 완성돼서 보관함에 저장했어요", "'${job.title}' is ready and saved to your library"), Toast.LENGTH_LONG,
                    ).show() else JobNotifier.ready(app, job)
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: JobCancelledException) {
                jobs.remove(job)
            } catch (e: IOException) {
                // 인터넷이 끊겼다: 다시 연결을 기다리지 않고 바로 취소한다 (2차 UAT).
                // 서버가 답은 했지만 거절한 것(ApiException)과 곡 파일을 못 연 것은 연결 문제가 아니다.
                if (e is FileGoneException || e is ApiException) fail(app, job, e) else dropOffline(app, job)
            } catch (e: Exception) {
                fail(app, job, e)
            }
        }
    }

    private fun fail(app: Context, job: ScoreJob, e: Exception) {
        job.phase = null
        val f = classify(e)
        job.rejected = e is JobFailedException && e.reason != null
        job.serverFailed = e is JobFailedException
        job.retryable = f.retry
        job.retryAt = System.currentTimeMillis() + (f.waitSec ?: 0) * 1000L
        job.error = f.message
        if (!f.retry) {
            // 이 곡 그대로는 다시 할 수 없다: 목록에서 빼고, 서버에 남은 실패 기록도 지운다.
            // 팝업의 '새로 만들기'로 밴드 구성·곡 올리기부터 다시 한다.
            jobs.remove(job)
            job.serverId?.let { ServerCleanup.deleteWork(app, job.id, it) }
        }
        // 실패를 알린다: 앱 안에서는 팝업, 앱을 안 보고 있으면 휴대폰 알림도.
        stopped = job
        if (!appVisible) JobNotifier.stopped(app, job, f.message)
    }

    /** 인터넷이 끊긴 곡을 이 폰에서 취소한 것으로 바꾼다. */
    fun offlineMessage() = tr(
        "인터넷 연결이 끊겨서 이 곡은 취소됐어요.\n인터넷을 확인하고 홈에서 다시 만들어 주세요.",
        "The connection dropped, so this song was cancelled.\nCheck the internet and start again from Home.",
    )

    /**
     * 인터넷이 끊긴 곡을 바로 취소한다: 진행률은 그 자리에서 멈추고, '진행 상태'에 이유와 '홈에서 다시 만들기'가 남는다.
     * 서버의 대기열에서도 뺀다: 지금은 서버에 닿지 않으니 지울 작업으로 기억해 두었다가 인터넷이 돌아오면 지운다
     * ([ServerCleanup]). 서버도 앱이 한동안 상태를 묻지 않은 곡은 스스로 취소한다 (server Worker.abandon).
     */
    fun dropOffline(app: Context, job: ScoreJob) {
        if (job.done || job.failed || job !in jobs) return
        job.runner?.cancel()
        job.phase = null
        job.queued = false
        job.cancelling = false
        job.cancelRequested = false
        job.rejected = false
        job.retryable = false
        job.offline = true
        job.error = offlineMessage()
        job.serverId?.let { ServerCleanup.deleteWork(app, job.id, it) }
        stopped = job
        if (!appVisible) JobNotifier.stopped(app, job, job.error!!)
    }

    @Volatile private var watching = false

    /**
     * 휴대폰의 인터넷 연결을 지켜본다 (MainActivity가 켤 때 부른다).
     * 연결이 모두 끊기면 만들고 있는 곡을 바로 취소하고, 다시 연결되면 못 지운 서버 작업을 지운다.
     */
    fun watchNetwork(ctx: Context) {
        if (watching) return
        val app = ctx.applicationContext
        val cm = app.getSystemService(ConnectivityManager::class.java) ?: return
        watching = true
        runCatching {
            cm.registerDefaultNetworkCallback(object : ConnectivityManager.NetworkCallback() {
                override fun onLost(network: Network) {
                    scope.launch {
                        // 와이파이 → 데이터처럼 바뀌는 중이면 잠깐 기다렸다가 정말 끊겼는지 본다.
                        delay(1_500)
                        // 백그라운드에서는 안드로이드가 앱의 네트워크를 막아도 끊긴 것으로 보일 수 있다:
                        // 그때는 취소하지 않고, 앱으로 돌아왔을 때 응답이 계속 없으면 취소한다.
                        if (appVisible && cm.activeNetwork == null) jobs.toList().forEach { dropOffline(app, it) }
                    }
                }
                override fun onAvailable(network: Network) {
                    ServerCleanup.retryPending(app)
                }
            })
        }.onFailure { watching = false }
    }

    private suspend fun runOnServer(app: Context, job: ScoreJob, audio: AudioFile) {
        val server = serverFactory(app)
        if (job.serverId == null) {
            if (!ServerSettings.isConfigured(app)) throw IOException("no server address")
            job.phase = tr("곡을 보내는 중", "Sending your song")
            val uploadStart = System.currentTimeMillis()
            val size = withContext(Dispatchers.IO) { UploadHistory.size(app, audio) }
            job.serverId = try {
                withContext(Dispatchers.IO) {
                    val input = app.contentResolver.openInputStream(audio.uri)
                        ?: throw FileGoneException()
                    input.use {
                        // lineup·original은 앱 이름 그대로(guitar2 = 기타 2대) 보내고,
                        // 서버가 unified.py 형식(keyboard,bass,guitar1|guitar2,drums / unknown)으로 바꾼다.
                        server.upload(it, audio.fileName, job.title, requestedParts(job.lineup),
                            original = job.original, lineup = job.lineup,
                            mode = if (job.personal) "personal" else "band", workId = job.id).also { id -> job.serverId = id }
                    }
                }
            } catch (e: Exception) {
                if (e !is CancellationException) AppEvents.log("upload_failed", props = mapOf(
                    "duration_ms" to System.currentTimeMillis() - uploadStart, "size" to size,
                    "error" to ((e as? ApiException)?.code?.let { "http_$it" } ?: e.javaClass.simpleName)))
                throw e
            }
            AppEvents.log("upload_done", job.serverId, mapOf("duration_ms" to System.currentTimeMillis() - uploadStart, "size" to size))
        }
        // An upload already in progress may finish after the user pressed cancel.
        // Keep its runner here until cancel() has sent the new server ID upstream.
        while (job.cancelRequested) delay(100)
        job.phase = null
        val id = job.serverId!!
        // 응답이 세 번(약 6초) 연속 없으면 인터넷이 끊긴 것으로 보고 취소한다 (다시 연결을 기다리지 않음, 2차 UAT).
        // 앱이 백그라운드에 있는 동안 못 받은 응답은 세지 않는다: 안드로이드가 막은 것이지 인터넷이 끊긴 것이 아니다.
        val tracker = ServerProgress(server, maxMissed = 2, countsMisses = { appVisible }, onStatus = { st ->
            // 차례를 기다리는 동안은 0% '대기 중'. 실제로 시작하면 1%부터 올린다.
            job.queued = st.state == "queued"
            if (!job.queued) job.bar.started()
            // 서버의 note는 개발 용어일 수 있어서 그대로 보여주지 않고, 사용자가 알 것만 바꿔 적는다.
            job.phase = when {
                st.state == "queued" && (st.queuePosition ?: 0) > 1 ->
                    tr("대기 중 · 앞에 ${st.queuePosition!! - 1}곡", "Waiting · ${st.queuePosition!! - 1} ahead")
                st.state == "queued" -> tr("대기 중 · 곧 시작해요", "Waiting · starting soon")
                else -> noteText(st.note)
            }
        })
        var shownStage: Stage? = null
        tracker.track(id).collect { p ->
            if (job.queued) return@collect
            if (p.stage != shownStage) {
                shownStage = p.stage
                AppEvents.log("progress_shown", id, mapOf("stage" to p.stage, "percentage" to (job.shown * 100).toInt()))
            }
            // 마지막 '완료'는 결과 파일을 다 받은 뒤에 보낸다.
            job.progress = if (p.done) p.copy(done = false, etaSec = 0) else p
        }
        job.queued = false
        job.phase = tr("완성된 악보를 받는 중", "Downloading your scores")
        val local = withContext(Dispatchers.IO) { ScoreStore.download(app, server, id, job.id) }
        val faint = Demo.faintParts(job.lineup, job.claimed, local.result.faintParts)
            .filter { it !in local.result.generatedParts }
        job.unrecognized = faint
        job.oneGuitarOnly = oneGuitarOnly(job.lineup, local.result)
        // ⚠️ 파트는 AI가 만든 것이 아니라 원곡에서 옮긴 파트이므로 ✨ 대상에서 뺀다.
        job.original = Demo.ordered(
            originalFromServer(job.lineup, local.result.originalParts, local.result.generatedParts) + faint,
        )
        job.phase = null
        job.progress = JobProgress(Stage.ARRANGE, 1, 1, 0, done = true)
        job.shown = 1f
        job.doneAt = System.currentTimeMillis()
    }

    /** 완성 후 이만큼 지난 곡은 '진행 상태' 목록에서 저절로 빠진다 (보관함에는 그대로). */
    const val DONE_CARD_TTL_MS = ScoreStore.AUDIO_TTL_MS

    /** 완성 후 24시간이 지난 카드를 목록에서 뺀다. 빠진 곡 수. */
    fun pruneFinished(now: Long = System.currentTimeMillis()): Int {
        val old = jobs.filter { j -> j.done && (j.doneAt ?: now) + DONE_CARD_TTL_MS <= now }
        old.forEach { remove(it) }
        return old.size
    }

    @Volatile private var pruning = false

    /** 앱이 켜져 있는 동안 1분마다 [pruneFinished]를 부른다 (MainActivity가 켤 때). */
    fun keepPruning() {
        if (pruning) return
        pruning = true
        scope.launch { while (true) { pruneFinished(); delay(60_000) } }
    }

    fun find(id: Long) = jobs.firstOrNull { it.id == id }

    /** Stop the server job first, then remove the card once the Pod is gone. */
    fun cancel(ctx: Context, job: ScoreJob) {
        if (job.done || job.failed) {
            remove(job)
            // 보관함에 저장하지 않은 결과는 다시 열 수 없으니 폰과 서버의 파일도 지운다 (NFR-07).
            // 실패한 곡도 서버에 남은 기록·음원을 지운다 (다시 시도 직후 지워도 항상 지워진다: 서버 #25).
            if ((job.done && !job.saved) || (job.failed && job.serverId != null)) ServerCleanup.deleteWork(ctx, job.id, job.serverId)
            return
        }
        if (job.cancelling) return
        AppEvents.log("job_cancelled", job.serverId)
        job.cancelling = true
        job.cancelRequested = true
        job.cancelError = null
        job.phase = tr("취소 중", "Cancelling")
        val app = ctx.applicationContext
        scope.launch {
            try {
                while (job.serverId == null && job.runner?.isActive == true) delay(100)
                val id = job.serverId
                if (id == null) {
                    job.runner?.cancel()
                    jobs.remove(job)
                    return@launch
                }
                val server = serverFactory(app)
                val state = withContext(Dispatchers.IO) { server.cancel(id) }
                if (state == "complete") {
                    job.cancelRequested = false
                    job.cancelling = false
                    job.phase = null
                    if (job.runner?.isActive != true) launch(app, job)
                    return@launch
                }
                if (state == "failed") {
                    job.cancelRequested = false
                    job.cancelling = false
                    job.phase = null
                    return@launch
                }
                job.runner?.cancel()
                if (state == "cancelled") {
                    jobs.remove(job)
                    return@launch
                }
                val stopped = withTimeoutOrNull(120_000) {
                    while (true) {
                        val status = withContext(Dispatchers.IO) { server.status(id) }
                        if (status.isCancelled || status.isDone || status.isFailed)
                            return@withTimeoutOrNull status.state
                        delay(500)
                    }
                    @Suppress("UNREACHABLE_CODE")
                    "running"
                }
                when (stopped) {
                    "cancelled" -> jobs.remove(job)
                    "complete", "failed" -> {
                        job.cancelRequested = false
                        job.cancelling = false
                        job.phase = null
                        launch(app, job) // completion or failure won the race
                    }
                    else -> {
                        job.cancelRequested = false
                        job.cancelling = false
                        job.cancelError = tr(
                            "취소됐는지 확인하지 못했어요. 다시 눌러 주세요.",
                            "Couldn't confirm the cancel. Tap again.",
                        )
                        launch(app, job)
                    }
                }
            } catch (e: Exception) {
                job.cancelRequested = false
                job.cancelling = false
                job.phase = null
                job.cancelError = tr(
                    "취소하지 못했어요. 인터넷을 확인하고 다시 눌러 주세요.",
                    "Couldn't cancel. Check the internet and tap again.",
                )
                if (job.runner?.isActive != true) launch(app, job)
            }
        }
    }

    /** 완성되거나 실패한 카드만 로컬 목록에서 지운다. 실행 중인 서버 작업은 cancel()을 쓴다. */
    fun remove(job: ScoreJob) {
        job.runner?.cancel()
        jobs.remove(job)
        if (stopped === job) stopped = null
    }

    /**
     * 서버가 진행 중에 보내는 짧은 안내(note, 한국어 개발용 문장)를 사용자 문장으로.
     * 모르는 안내는 보여주지 않는다 (단계 이름이 대신 보인다).
     */
    fun noteText(note: String?): String? {
        if (note.isNullOrBlank()) return null
        val count = Regex("""\((\d+)/(\d+)\)""").find(note)?.value
        return when {
            "PDF" in note && "다시" in note ->
                tr("PDF를 다시 만드는 중", "Making the PDF again") + (count?.let { " $it" } ?: "")
            "GPU" in note -> tr("앞의 곡이 끝나길 기다리는 중", "Waiting for the song before yours")
            "agent" in note -> tr("곧 시작해요 · 준비하는 중", "Starting soon · getting ready")
            else -> null
        }
    }

    /** 실패를 어떻게 보여줄지: 안내 문장, 이 곡 그대로 다시 시도할 수 있는지, 기다릴 시간(초). */
    data class Failure(val message: String, val retry: Boolean, val waitSec: Int? = null)

    /**
     * 실패 이유를 나눈다 (조수빈 'ROCKY 곡 처리 결과별 동작', 서버 #25).
     * - 다시 시도할 수 있음: 서버가 retryable로 알려 준 실패(PDF 준비 실패·시간 초과·처리 오류), 인터넷 끊김
     * - 새로 만들어야 함: 입력 거부(짧음·무음·밴드 곡 아님), 작업 컴퓨터 없음, 업로드 중 서버 재시작,
     *   올린 음원이 서버에 없음(410), 파일 크기·형식·구성 거절(413·415·422), 파일을 못 엶, 옛 서버의 실패
     */
    fun classify(e: Exception): Failure = when (e) {
        is FileGoneException -> Failure(failureMessage(e), retry = false)
        // 서버에서 처리하다 실패한 곡은 같은 파일로 다시 돌려도 안 될 수 있어서(깨진 파일 등) 다시 시도를 주지 않는다.
        // 목록에서 빼고 이유를 팝업으로 알린다. '다시 시도'는 인터넷·서버 연결 문제(아래)일 때만.
        is JobFailedException -> when {
            e.reason != null -> Failure(rejectionMessage(e.reason), retry = false)
            else -> Failure(serverFailureMessage(e.errorCode, e.retryFrom, e.userMessage, null), retry = false)
        }
        is ApiException -> when (e.code) {
            401 -> Failure(failureMessage(e), retry = true)  // 키가 맞지 않음 (예전 앱). 다시 시도는 남겨 둔다
            404, 410, 413, 415, 422 -> Failure(failureMessage(e), retry = false)
            else -> Failure(failureMessage(e), retry = true)
        }
        else -> Failure(failureMessage(e), retry = true)  // 인터넷 끊김 등
    }

    /** 서버 처리 실패(#25 error_code)를 사용자 문장으로. 무엇이 일어났고, 다시 시도하면 무엇을 하는지. */
    fun serverFailureMessage(code: String?, retryFrom: String?, serverMessage: String?, waitSec: Int?): String {
        // 사용자 말로: 무엇이 안 됐는지 + 어떻게 하면 되는지. (채보·단계·프로그램 같은 말은 쓰지 않는다)
        return when (code) {
            "pdf_network" -> tr(
                "악보를 PDF로 만드는 중에 오류가 났어요.\n잠시 뒤 새로 만들어 주세요.",
                "Something went wrong while making the PDF. Please make it again in a moment.",
            )
            "timeout" -> tr(
                "악보를 만드는 데 너무 오래 걸렸어요.\n잠시 뒤 새로 만들어 주세요.",
                "Making the scores took too long.\nPlease try making it again later.",
            )
            "pipeline_error" -> tr(
                "이 파일로 악보를 만드는 중에 오류가 났어요.\n깨진 파일이거나 처리할 수 없는 곡일 수 있어요.\n파일을 확인하고 새로 만들어 주세요.\n계속 안 되면 팀에게 알려 주세요.",
                "Something went wrong while making scores from this file.\nIt may be damaged or unsupported.\nPlease check the file and try again; tell the team if it keeps happening.",
            )
            "no_agent" -> tr(
                "지금은 악보를 만들 수 없는 상태예요.\n잠시 뒤 새로 만들어 보고, 계속 안 되면 팀에게 알려 주세요.",
                "Scores can't be made right now.\nTry again later, and tell the team if it keeps happening.",
            )
            "upload_interrupted" -> tr(
                "곡을 보내는 중에 연결이 끊겼어요.\n곡을 다시 올려 주세요.",
                "The connection dropped while sending the song.\nPlease upload it again.",
            )
            // 앱이 모르는 새 종류: 서버 안내(한국어)가 있으면 그대로, 없으면 일반 문장.
            else -> serverMessage?.takeIf { AppSettings.lang == Lang.KO } ?: tr(
                "악보를 만들지 못했어요.\n곡을 다시 올려 주세요.",
                "Couldn't make the scores.\nPlease upload the song again.",
            )
        }
    }

    /** 로그아웃하면 다른 회원에게 보이지 않게 비운다. */
    fun clear(ctx: Context) {
        jobs.toList().forEach { if (!it.done && !it.failed) cancel(ctx, it) else it.runner?.cancel() }
        jobs.clear()
        stopped = null
    }

    /**
     * 기타 2대를 골랐는데 원곡에 기타가 없어서 파이프라인이 기타를 1대만 만들었는지
     * (서버 결과 guitars_delivered = 1). 그러면 결과 화면에 안내를 띄우고 기타 1대 곡으로 저장한다.
     */
    fun oneGuitarOnly(lineup: List<String>, result: com.team3.rocky.server.JobResult): Boolean =
        result.guitarsDelivered == 1 && Demo.GUITAR2 in lineup

    /** 보관함에 저장할 악기들. 기타를 1대만 만들었으면 기타 2 칸을 뺀다. */
    fun savedInstruments(lineup: List<String>, oneGuitarOnly: Boolean): List<String> =
        if (oneGuitarOnly) lineup - Demo.GUITAR2 else lineup

    /** 앱의 파트 이름 → 서버(unified.py --requested)의 악기 이름. 기타 2대도 guitar 하나로 보낸다. */
    fun requestedParts(parts: List<String>): List<String> =
        parts.map { if (it == Demo.GUITAR2) "guitar" else it }
            .filter { it in Demo.INSTRUMENTS }
            .distinct()

    /**
     * 서버가 판단한 원곡 구성을 앱의 파트 이름으로.
     * 원곡에 기타가 있으면 기타 2도 원곡 파트로 본다. 단 서버가 기타를 새로 만들었으면
     * (generated_parts에 guitar, 원곡 기타 1대 → 우리 밴드 2대) 기타 2는 AI 생성 파트다.
     */
    fun originalFromServer(lineup: List<String>, serverOriginal: List<String>,
                           generated: List<String> = emptyList()): List<String> {
        val set = serverOriginal.filter { it in Demo.INSTRUMENTS }.toMutableSet()
        if ("guitar" in set && Demo.GUITAR2 in lineup && "guitar" !in generated) set += Demo.GUITAR2
        return Demo.ordered(set)
    }

    /** 실패 이유를 사용자가 알아들을 말로. 서버·HTTP 같은 말은 쓰지 않고, 무엇을 하면 되는지 적는다. */
    /** 서버가 입력을 거부한 이유(reason 코드)를 사용자 문장으로. 서버 안내는 한국어뿐이라 앱에서 바꾼다. */
    fun rejectionMessage(reason: String): String = when (reason) {
        "too_short" -> tr("곡이 너무 짧아서 악보를 만들 수 없어요.\n30초 넘는 곡을 올려 주세요.", "The song is too short.\nPlease upload one longer than 30 seconds.")
        "silent" -> tr("소리가 거의 없는 파일이에요.\n다른 파일을 올려 주세요.", "The file is almost silent.\nPlease pick another one.")
        else -> tr(
            "밴드 악기 소리가 거의 들리지 않아요.\n밴드 곡을 올려 주세요.",
            "Hardly any band instruments.\nPlease upload a band song.",
        )
    }

    fun failureMessage(e: Exception): String = when (e) {
        is FileGoneException -> tr(
            "곡 파일을 열 수 없어요. 새로 만들기에서 곡을 다시 골라 주세요.",
            "Can't open the file. Pick it again in a new score.",
        )
        // 입력 거부(밴드 곡이 아님 등): 다시 시도해도 같은 결과라 이유만 알려 준다.
        is JobFailedException -> if (e.reason != null) rejectionMessage(e.reason)
            else serverFailureMessage(e.errorCode, e.retryFrom, e.userMessage, e.retryAfterSec)
        is ApiException -> when (e.code) {
            401 -> tr("접속할 수 없어요.\n앱을 최신 버전으로 업데이트해 주세요.", "Can't connect.\nPlease update the app to the latest version.")
            413 -> tr("파일이 너무 커요.\n더 짧은 곡이나 MP3 파일로 올려 주세요.", "The file is too big.\nTry a shorter song or an MP3.")
            415 -> tr("MP3·WAV·FLAC·OGG 파일만 올릴 수 있어요.", "Only MP3, WAV, FLAC or OGG files can be used.")
            // 422는 악기 구성·모드·기타 대수 등 여러 입력 검사에서 온다: 한 가지 이유로 단정하지 않는다.
            422 -> tr(
                "고른 악기 구성으로는 만들 수 없어요. 새로 만들기에서 악기를 다시 골라 주세요.",
                "This instrument choice can't be made. Pick the instruments again in a new score.",
            )
            404 -> tr("만들던 곡을 찾을 수 없어요.\n곡을 다시 올려 주세요.", "Couldn't find this song.\nPlease upload it again.")
            410 -> tr("이어서 만들 곡 파일이 없어요.\n곡을 다시 올려 주세요.", "The song file is gone.\nPlease upload it again.")
            // 오류 번호는 보여주지 않는다 (Nielsen 9: 쉬운 말로, 해결 방법과 함께).
            else -> tr("문제가 생겼어요.\n잠시 뒤 다시 시도해 주세요.", "Something went wrong.\nRetry in a moment.")
        }
        is IOException -> tr(
            "인터넷에 연결할 수 없어요. 확인 후 다시 시도해 주세요.",
            "No connection. Check and retry.",
        )
        else -> tr("문제가 생겼어요.\n다시 시도해 주세요.", "Something went wrong.\nRetry.")
    }
}

/** 고른 음원 파일을 더 이상 열 수 없을 때 (파일이 지워졌거나 읽기 권한이 사라짐). */
class FileGoneException : IOException("audio file is gone")

/**
 * [block]을 실행한다. 앱이 백그라운드에 있는 동안 생긴 연결 오류는 안드로이드가 앱의 네트워크를 막은 것이라
 * 인터넷이 끊긴 것으로 보지 않는다: 앱이 다시 보일 때까지 기다렸다가 처음부터 다시 한다 (서버에 올린 뒤에만).
 * 진행 상태 묻기뿐 아니라 완성 뒤 결과 받기도 여기에 들어간다 (2026-12-05 베타 점검, PR #93 리뷰).
 * 앱이 보이는 중에 난 오류, 서버가 거절한 것, 곡 파일이 없어진 것은 그대로 던진다.
 */
internal suspend fun <T> retryWhenBackOnScreen(
    isVisible: () -> Boolean,
    uploaded: () -> Boolean,
    /** 앱이 마지막으로 백그라운드로 간 때. 오류가 늦게 나와서 그사이 앱으로 돌아왔어도 백그라운드 탓으로 본다. */
    lastHiddenAt: () -> Long = { 0L },
    waitMs: Long = 1_000,
    clock: () -> Long = System::currentTimeMillis,
    block: suspend () -> T,
): T {
    while (true) {
        val startedAt = clock()
        try {
            return block()
        } catch (e: IOException) {
            val hidden = !isVisible() || lastHiddenAt() >= startedAt
            if (e is FileGoneException || e is ApiException || !uploaded() || !hidden) throw e
            while (!isVisible()) delay(waitMs)
        }
    }
}
