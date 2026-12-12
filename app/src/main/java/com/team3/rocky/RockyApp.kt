@file:OptIn(ExperimentalMaterial3Api::class)

package com.team3.rocky

import androidx.compose.material3.Checkbox
import androidx.compose.foundation.combinedClickable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.DisposableEffect
import com.team3.rocky.server.ServerCleanup
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.IntrinsicSize
import android.net.Uri
import com.team3.rocky.showMessage
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.basicMarquee
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.foundation.selection.selectable
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.ripple
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.team3.rocky.auth.AccountScreen
import com.team3.rocky.auth.AuthRepository
import com.team3.rocky.auth.LoginScreen
import com.team3.rocky.auth.PasswordResetScreen
import com.team3.rocky.auth.ProfileSync
import com.team3.rocky.auth.SignUpScreen
import com.team3.rocky.auth.User
import com.team3.rocky.band.BandDetailScreen
import com.team3.rocky.band.BandJoinScreen
import com.team3.rocky.band.BandListScreen
import com.team3.rocky.band.BandRepository
import com.team3.rocky.band.PickScoreScreen
import com.team3.rocky.band.ShareToBandScreen
import com.team3.rocky.progress.AudioFile
import com.team3.rocky.progress.ScoreJob
import com.team3.rocky.progress.JobNotifier
import com.team3.rocky.progress.ScoreJobs
import com.team3.rocky.progress.Stage
import com.team3.rocky.progress.formatEta
import com.team3.rocky.server.RockyApi
import com.team3.rocky.server.LibrarySync
import com.team3.rocky.server.MemberApi
import com.team3.rocky.server.ScoreStore
import com.team3.rocky.band.SharedScore
import com.team3.rocky.server.ServerSettings
import com.team3.rocky.server.Backend
import com.team3.rocky.telemetry.AppEvents
import kotlinx.coroutines.Dispatchers
import androidx.compose.runtime.rememberCoroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

// ---------- 화면 목록 ----------
sealed class Screen {
    object Login : Screen()                                       // 0. 로그인
    object SignUp : Screen()                                      // 0-1. 회원가입
    object ResetPassword : Screen()                               // 0-3. 비밀번호 찾기
    object Account : Screen()                                     // 0-2. 내 정보
    object Main : Screen()                                        // 1. 하단 탭 (홈 / 진행 상태 / 보관함 / 내 밴드)
    object Lineup : Screen()                                      // 2. 우리 밴드 구성 (1/2단계)
    object Upload : Screen()                                      // 3. 곡 올리기 (2/2단계) → 악보 만들기 시작
    // 5. 결과. 밴드에서 열면 myPart(이 밴드에서 내 파트) 악보를 먼저 보여준다.
    class Result(val work: Work, val myPart: String? = null, val jobId: Long? = null) : Screen()
    object BandJoin : Screen()                                    // 7-1. 밴드 만들기·참여
    class BandDetail(val bandId: Long) : Screen()                 // 7-2. 밴드 상세
    class ShareToBand(val works: List<Work>) : Screen()           // 7-3. 결과·보관함 → 밴드에 공유 (여러 곡)
    class PickScore(val bandId: Long) : Screen()                  // 7-4. 밴드 → 보관함 악보 공유
}

enum class Tab(private val ko: String, private val en: String) {
    NEW("홈", "Home"), PROGRESS("진행 상태", "Progress"), STORAGE("보관함", "Library"), BANDS("내 밴드", "Bands");

    val label get() = tr(ko, en)
}

@Composable
fun RockyApp() {
    val ctx = LocalContext.current
    // 처음 켜면 바로 앱 화면(로그인 안 했으면 로그인)이 나온다. 이용 약관은 회원가입 화면에서 동의한다.
    val auth = remember { AuthRepository(ctx) }
    val bands: BandRepository = remember { Backend.bands(ctx) }
    // 앱을 켤 때 로그인 상태가 남아 있으면 바로 홈, 아니면 로그인 화면에서 시작한다.
    var user by remember { mutableStateOf(auth.currentUser()) }
    val stack = remember { mutableStateListOf(if (user != null) Screen.Main else Screen.Login) }
    // 사용 안내 슬라이드는 처음 로그인(회원가입)해서 홈에 들어왔을 때 한 번 저절로 뜬다.
    // 닫으면 이 휴대폰에서는 다시 저절로 뜨지 않고, 홈 '이렇게 만들어요'에서 다시 볼 수 있다.
    var guideDone by remember { mutableStateOf(FirstRun.guideOff(ctx) || FirstRun.guideShownThisRun) }
    if (user != null && !guideDone) {
        LaunchedEffect(Unit) { AppEvents.log("guide_opened") }
        OnboardingDialog(onDone = { FirstRun.guideShownThisRun = true; guideDone = true })
    }
    var tab by remember { mutableStateOf(Tab.NEW) }
    var lineup by remember { mutableStateOf(setOf<String>()) }
    // 개인 연습용(내가 연주할 악기만)인지, 밴드 합주용인지.
    var personal by remember { mutableStateOf(false) }
    // 프로필 사진을 바꾸면 숫자를 올려서 다시 읽게 한다.
    var photoVersion by remember { mutableIntStateOf(0) }
    val appScope = androidx.compose.runtime.rememberCoroutineScope()

    fun go(s: Screen) { stack.add(s) }
    fun back() { if (stack.size > 1) stack.removeAt(stack.lastIndex) }
    // 로그인·로그아웃 뒤에는 이전 화면으로 돌아갈 수 없게 쌓인 화면을 비운다.
    // Keep the navigation stack nonempty while Compose observes each update.
    fun restart(s: Screen) {
        stack.add(s)
        while (stack.size > 1) stack.removeAt(0)
    }
    fun signedIn(u: User) { user = u; tab = Tab.NEW; restart(Screen.Main); LibrarySync.syncSoon(ctx) }

    // 한 계정은 한 폰에서만: 다른 폰에서 로그인해서(경고를 확인하고 넘어감) 서버가 이 폰의 로그인을 끝냈으면,
    // 진행 중인 곡을 취소하고(ScoreJobs.clear) 로그인 화면으로 보낸다. 어느 회원 API든 401 "login required"면 온다.
    var kicked by remember { mutableStateOf<Boolean?>(null) }   // true: 취소한 곡이 있음
    DisposableEffect(Unit) {
        MemberApi.onLoginRequired = {
            appScope.launch(Dispatchers.Main) {
                if (user != null) {
                    val hadRunning = ScoreJobs.runningCount > 0
                    auth.forget(); ScoreJobs.clear(ctx); user = null; kicked = hadRunning; restart(Screen.Login)
                }
            }
        }
        onDispose { MemberApi.onLoginRequired = null }
    }
    // 켤 때와 로그인할 때 보관함을 서버와 맞추고, 로그인해 있는 동안 30초마다 이 폰의 로그인이 살아 있는지 본다
    // (다른 폰이 넘어가면 돌리던 곡이 바로 취소되도록). 서버에 닿지 않으면 그냥 넘어간다.
    // '내 정보'(닉네임·악기·사진·다크 모드·언어)도 같은 때 서버와 맞춘다: 다른 폰에서 바꾼 것이 이 폰에도 보이게.
    suspend fun pullProfile() {
        val pulled = withContext(Dispatchers.IO) { runCatching { ProfileSync.pull(ctx) }.getOrNull() } ?: return
        val me = user ?: return
        pulled.user?.let { if (it.id == me.id) user = it }
        if (pulled.photoChanged) photoVersion++
        pulled.dark?.let { AppSettings.setDark(ctx, it) }
        pulled.lang?.let { AppSettings.setLang(ctx, it) }
    }
    LaunchedEffect(user?.id) {
        if (user == null) return@LaunchedEffect
        runCatching { LibrarySync.sync(ctx) }
        val token = AuthRepository.token(ctx)?.takeIf { it.isNotEmpty() && !Backend.local } ?: return@LaunchedEffect
        pullProfile()
        while (true) {
            delay(30_000)
            // GET /me 한 번으로 로그인 확인(401이면 onLoginRequired)과 '내 정보' 맞추기를 같이 한다.
            pullProfile()
        }
    }
    kicked?.let { cancelled ->
        AlertDialog(
            onDismissRequest = { kicked = null },
            title = { Text(tr("로그아웃됐어요", "You were logged out")) },
            text = {
                Text(
                    tr("다른 핸드폰에서 이 계정으로 로그인해서\n이 기기에서는 로그아웃됐어요.",
                        "This account was logged in on another phone,\nso it was logged out here.") +
                        if (cancelled) tr("\n돌리고 있던 곡은 취소됐어요.", "\nThe song being made was cancelled.") else "",
                )
            },
            confirmButton = { TextButton(onClick = { kicked = null }) { Text(tr("확인", "OK")) } },
        )
    }
    fun newScore(preset: Set<String>, personalMode: Boolean = false, chosen: Boolean = false) {
        if (chosen) AppEvents.log("mode_chosen", props = mapOf("mode" to if (personalMode) "personal" else "band"))
        personal = personalMode; lineup = preset; go(Screen.Lineup)
    }
    // 안드로이드 13 이상: 앱을 안 보는 동안 멈추면 알림으로 알리려면 허용이 필요하다. 악보를 만들기 시작할 때 묻는다.
    val askNotifications = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { }
    fun openTab(t: Tab) { tab = t; restart(Screen.Main) }

    // 다른 밴드원이 공유한 악보와 다른 폰에서 만든 내 악보는 이 폰에 파일이 없으므로, 처음 열 때 서버에서 받는다.
    var fetching by remember { mutableStateOf(false) }
    fun openWork(work: Work, job: String?, part: String? = null) {
        AppEvents.resultTappedAt = System.currentTimeMillis()
        if (job == null || ScoreStore.load(ctx, work.id) != null) {
            go(Screen.Result(work, myPart = part)); return
        }
        fetching = true
        appScope.launch {
            val ok = withContext(Dispatchers.IO) {
                runCatching { ScoreStore.download(ctx, RockyApi.from(ctx), job, work.id) }.isSuccess
            }
            fetching = false
            if (ok) go(Screen.Result(work, myPart = part))
            else {
                AppEvents.error("score_download_failed", job)
                showMessage(
                    ctx, tr("악보를 받지 못했어요. 인터넷 연결을 확인해 주세요", "Couldn't get the score. Check your internet connection"), long = true)
            }
        }
    }
    if (fetching) AlertDialog(
        onDismissRequest = {},
        title = { Text(tr("악보 받는 중", "Getting the score")) },
        text = { Text(tr("서버에서 악보를 받고 있어요…", "Downloading the score from the server…")) },
        confirmButton = {},
    )

    // 탭 화면에서 뒤로가기를 누르면 먼저 '새 악보' 탭으로 돌아간다.
    BackHandler(enabled = stack.size > 1 || (stack.last() == Screen.Main && tab != Tab.NEW)) {
        if (stack.size > 1) back() else tab = Tab.NEW
    }

    // 악보 만들기가 실패하면 어느 화면에 있든 팝업으로 알린다.
    // (앱을 안 보고 있었다면 휴대폰 알림도 갔고, 돌아왔을 때 이 팝업이 보인다.)
    // - 이 곡 그대로 다시 할 수 있으면 '다시 시도' (서버가 기다리라고 하면 남은 초를 세고 나서)
    // - 아니면 곡은 이미 목록에서 빠졌고 '새로 만들기'로 우리 밴드 구성·곡 올리기부터 다시 한다.
    val stoppedJob = ScoreJobs.stopped
    if (stoppedJob != null && user != null) {
        LaunchedEffect(stoppedJob) {
            AppEvents.error(
                when { stoppedJob.offline -> "job_offline"; stoppedJob.rejected -> "job_rejected"; else -> "job_failed" },
                stoppedJob.serverId,
            )
        }
        val wait = retryCountdown(stoppedJob)
        AlertDialog(
            onDismissRequest = { ScoreJobs.stopped = null },
            icon = { WarnIcon(MaterialTheme.colorScheme.error, 28.dp) },
            title = {
                Text(
                    when {
                        stoppedJob.offline -> tr("인터넷 연결이 끊겼어요", "You're offline")
                        stoppedJob.rejected -> tr("이 곡으로는 악보를 만들 수 없어요", "Can't make scores from this song")
                        else -> tr("악보를 만들지 못했어요", "Couldn't make the scores")
                    },
                    textAlign = TextAlign.Center,
                )
            },
            text = {
                Column {
                    Text("'${stoppedJob.title}'", fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Spacer(Modifier.height(6.dp))
                    Text(stoppedJob.error ?: tr("문제가 생겼어요.", "Something went wrong."), lineHeight = 20.sp)
                    if (!stoppedJob.retryable && !stoppedJob.offline) {
                        Spacer(Modifier.height(8.dp))
                        Text(
                            tr("목록에서 뺐어요.\n새로 만들기에서 처음부터 다시 할 수 있어요.",
                                "Removed from the list.\nYou can start over with a new score."),
                            fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, lineHeight = 18.sp,
                        )
                    }
                }
            },
            confirmButton = {
                if (stoppedJob.offline) {
                    // 인터넷이 끊겨 취소된 곡: 홈에서 다시 시작한다. '진행 상태'에 이유를 적은 카드가 남는다.
                    TextButton(onClick = { ScoreJobs.stopped = null; openTab(Tab.NEW) }) { Text(tr("홈으로", "Go home")) }
                } else if (stoppedJob.retryable) {
                    TextButton(enabled = wait == 0, onClick = { val j = stoppedJob; ScoreJobs.stopped = null; ScoreJobs.retry(ctx, j) }) {
                        Text(if (wait > 0) tr("${wait}초 뒤 다시 시도", "Retry in ${wait}s") else tr("다시 시도", "Retry"))
                    }
                } else {
                    TextButton(onClick = {
                        val j = stoppedJob; ScoreJobs.stopped = null
                        // 같은 우리 밴드 구성으로 채워 두고 1단계부터. 거절된 곡이면 다른 곡을 고르면 된다.
                        newScore(j.lineup.toSet(), j.personal)
                    }) { Text(tr("새로 만들기", "New score")) }
                }
            },
            dismissButton = {
                // 다시 시도할 수 있는 곡과 인터넷이 끊겨 취소된 곡은 닫아도 '진행 상태' 탭의 그 곡 카드에 이유가 남아 있다.
                TextButton(onClick = { ScoreJobs.stopped = null }) {
                    Text(tr("닫기", "Close"), color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            },
        )
    }

    // screen_view (Beta Testing Plan 3.2) and the screen name for crash reports
    val top = stack.last()
    LaunchedEffect(top, tab) {
        val name = screenName(top, tab)
        AppEvents.screen(name)
        if (name == "library") AppEvents.log("library_opened")
    }

    Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
        when (val s = stack.last()) {
            Screen.Login -> LoginScreen(auth, onLoggedIn = { FirstRun.agreedBySignIn(ctx); AppEvents.log("login_done"); signedIn(it) }, onSignUp = { go(Screen.SignUp) },
                onForgotPassword = { go(Screen.ResetPassword) })
            Screen.SignUp -> SignUpScreen(auth, onBack = { back() }, onSignedUp = { FirstRun.agreedBySignIn(ctx); AppEvents.log("signup_done"); signedIn(it) })
            Screen.ResetPassword -> PasswordResetScreen(auth, onBack = { back() }, onDone = { back() })
            Screen.Account -> user?.let { u ->
                AccountScreen(
                    u, auth, photoVersion,
                    onBack = { back() },
                    onUpdated = { updated ->
                        user = updated
                        photoVersion++
                        appScope.launch { bands.updateNickname(updated) }
                    },
                    // 남은 앱 이벤트를 이 계정으로 보낸 뒤에 서버 로그인을 끊는다 (logout의 백그라운드 스레드에서, 최대 3초).
                    onLogout = { auth.logout(beforeRevoke = { AppEvents.flushBeforeLogout() }); ScoreJobs.clear(ctx); user = null; restart(Screen.Login) },
                    // 탈퇴는 AuthRepository.deleteAccount가 세션까지 지운 뒤에 온다.
                    onDeleted = { ScoreJobs.clear(ctx); user = null; restart(Screen.Login) },
                )
            }
            Screen.Main -> user?.let { u ->
                MainTabs(
                    user = u, bands = bands, tab = tab, photoVersion = photoVersion,
                    onTab = { tab = it },
                    onAccount = { go(Screen.Account) },
                    // 악기 선택 화면은 아무것도 고르지 않은 상태로 시작한다 (2차 UAT 준비 피드백).
                    onPersonal = { newScore(emptySet(), personalMode = true, chosen = true) },
                    onBand = { newScore(emptySet(), personalMode = false, chosen = true) },
                    onOpenJob = { job ->
                        AppEvents.resultTappedAt = System.currentTimeMillis()
                        go(Screen.Result(job.toWork(), jobId = job.id))
                    },
                    onOpenWork = { openWork(it, it.jobId) },
                    onShareWork = { go(Screen.ShareToBand(it)) },
                    onOpenBand = { go(Screen.BandDetail(it)) },
                    onAddBand = { go(Screen.BandJoin) },
                )
            }
            Screen.Lineup -> {
                if (personal) PersonalPickScreen(
                    picked = lineup,
                    onToggle = { lineup = Demo.soloPick(lineup, it) },
                    onGuitars = { lineup = Demo.setGuitarCount(lineup, it) },
                    onBack = { back() },
                    onNext = { instrumentsChosen(lineup); go(Screen.Upload) },
                ) else BandStageScreen(
                    lineup = lineup,
                    onChange = { lineup = it },
                    onBack = { back() },
                    onNext = { instrumentsChosen(lineup); go(Screen.Upload) },
                )
            }
            Screen.Upload -> UploadScreen(
                onBack = { back() },
                onStart = { title, audio ->
                    // 원곡 악기는 묻지 않는다: 비워서 보내면 모델이 듣고 판단한다.
                    // 개인 연습용은 곡 이름 뒤에 악기를 붙인다 (예: '곡 이름_드럼').
                    val name = if (personal) Demo.personalTitle(lineup, title) else title
                    if (UploadHistory.seenBefore(ctx, audio)) AppEvents.log("same_file_uploaded")
                    ScoreJobs.start(ctx, name, Demo.ordered(lineup), emptyList(), audio = audio, personal = personal)
                    if (JobNotifier.needsPermission(ctx)) askNotifications.launch(android.Manifest.permission.POST_NOTIFICATIONS)
                    openTab(Tab.PROGRESS)
                },
            )
            is Screen.Result -> key(s.work.id) {
                ResultScreen(
                    work = s.work,
                    myPart = s.myPart,
                    onBack = { back() },
                    onSaved = { s.jobId?.let { ScoreJobs.find(it) }?.saved = true },
                    onShareToBand = { go(Screen.ShareToBand(listOf(s.work))) },
                )
            }

            // ---------- 나의 밴드 ----------
            Screen.BandJoin -> user?.let { u ->
                BandJoinScreen(u, bands, onBack = { back() }, onDone = { id ->
                    // 만들기·참여 화면은 뒤로가기에서 빼고 바로 밴드 상세로 간다.
                    stack.removeAt(stack.lastIndex)
                    go(Screen.BandDetail(id))
                })
            }
            is Screen.BandDetail -> user?.let { u ->
                BandDetailScreen(
                    u, bands, s.bandId,
                    onBack = { back() },
                    onOpenScore = { score, part -> openWork(score.work, score.jobId, part) },
                    onShareScore = { go(Screen.PickScore(s.bandId)) },
                    // 밴드 멤버들이 맡은 파트를 새 악보의 기본 구성으로 쓴다.
                    onNewScore = { parts -> newScore(Demo.lineupOf(parts), personalMode = false, chosen = true) },
                    onLeft = { back() },
                )
            }
            is Screen.ShareToBand -> user?.let { u ->
                ShareToBandScreen(
                    u, bands, s.works,
                    onBack = { back() },
                    onShared = { back() },
                    onAddBand = { go(Screen.BandJoin) },
                )
            }
            is Screen.PickScore -> user?.let { u ->
                PickScoreScreen(u, bands, s.bandId, onBack = { back() })
            }
        }
    }
}

// ---------- 공통 화면 틀 ----------
@Composable
fun Page(
    title: String,
    onBack: (() -> Unit)?,
    modifier: Modifier = Modifier,
    bottom: (@Composable () -> Unit)? = null,
    actions: @Composable RowScope.() -> Unit = {},
    /** 위 제목 줄, 아래 버튼 줄과 내용 사이에 구분선을 넣는다. */
    dividers: Boolean = false,
    content: @Composable ColumnScope.() -> Unit,
) {
    val cs = MaterialTheme.colorScheme
    Scaffold(
        modifier = modifier,
        containerColor = cs.background,
        topBar = {
            Column {
                TopAppBar(
                    // 긴 제목은 옆으로 흘러가며 끝까지 보여준다.
                    title = { Text(title, fontWeight = FontWeight.Bold, maxLines = 1, modifier = Modifier.basicMarquee()) },
                    navigationIcon = {
                        // 소프트 엠보스: 뒤로 버튼은 작게 떠 있는 동그라미.
                        if (onBack != null) Box(
                            Modifier.padding(start = 8.dp).size(40.dp).raised(CircleShape, cs, lift = 4.dp)
                                .clickable(onClick = onBack),
                            contentAlignment = Alignment.Center,
                        ) {
                            Text("←", fontSize = 20.sp, color = cs.onSurface, modifier = Modifier.semantics { contentDescription = tr("뒤로", "Back") })
                        }
                    },
                    actions = actions,
                    colors = TopAppBarDefaults.topAppBarColors(containerColor = cs.background),
                )
                if (dividers) HorizontalDivider(color = cs.outlineVariant)
            }
        },
        bottomBar = {
            if (bottom != null) Column {
                if (dividers) HorizontalDivider(color = cs.outlineVariant)
                // 갤럭시의 홈·뒤로 버튼 줄(내비게이션 바)에 버튼이 가리지 않게 그 높이만큼 띄운다.
                // 내비게이션 바가 0으로 오는 기기(제스처 막대를 숨긴 갤럭시 등)도 있어서 아래 여백을 넉넉히 둔다.
                Box(
                    Modifier.windowInsetsPadding(BottomSystemBars)
                        .padding(start = 20.dp, end = 20.dp, top = 12.dp, bottom = 20.dp),
                ) { bottom() }
            }
        },
    ) { pad ->
        Column(
            Modifier.padding(pad).consumeWindowInsets(pad).fillMaxSize().padding(horizontal = 20.dp),
            content = content,
        )
    }
}

/** 이름 바꾸기 등에 쓰는 한 줄 입력 창. */
@Composable
fun TextInputDialog(
    title: String,
    initial: String,
    label: String,
    maxLength: Int,
    emoji: Boolean = false,
    validate: (String) -> String? = { if (it.isBlank()) tr("내용을 입력해 주세요", "Please type something") else null },
    onDismiss: () -> Unit,
    onConfirm: (String) -> Unit,
) {
    var value by remember { mutableStateOf(initial) }
    val error = validate(value)
    fun limit(s: String) = if (s.codePointCount(0, s.length) <= maxLength) s
    else s.substring(0, s.offsetByCodePoints(0, maxLength))
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = {
            Column {
                OutlinedTextField(
                    value = value, onValueChange = { value = limit(it) }, label = { Text(label) },
                    singleLine = true, isError = error != null && value.isNotEmpty(),
                    supportingText = {
                        Text(error.takeIf { value.isNotEmpty() } ?: "${value.trim().codePointCount(0, value.trim().length)} / $maxLength")
                    },
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
                    modifier = Modifier.fillMaxWidth(),
                )
                if (emoji) EmojiRow { value = limit(value + it) }
            }
        },
        confirmButton = {
            TextButton(onClick = { onConfirm(value.trim()) }, enabled = error == null) { Text(tr("저장", "Save")) }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text(tr("취소", "Cancel")) } },
    )
}

/** 누르면 이모티콘을 입력칸에 붙인다. */
@OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)
@Composable
fun EmojiRow(onPick: (String) -> Unit) {
    val cs = MaterialTheme.colorScheme
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        QUICK_EMOJI.forEach { e ->
            Box(
                Modifier.size(38.dp).raised(RoundedCornerShape(10.dp), cs, lift = 3.dp).clickable { onPick(e) },
                contentAlignment = Alignment.Center,
            ) { Text(e, fontSize = 18.sp) }
        }
    }
}

/** 안내 문구. 회색 작은 글씨 대신 배경이 있는 상자에 또렷한 글씨로 보여준다. */
@Composable
fun InfoNote(text: String, modifier: Modifier = Modifier, strong: Boolean = false) {
    val cs = MaterialTheme.colorScheme
    // 안내가 잘 안 보인다는 의견(UAT): 글자를 키우고, 주황 테두리·옅은 주황 바탕으로 눈에 띄게 한다.
    val shape = RoundedCornerShape(12.dp)
    Text(
        text,
        fontSize = 15.sp, lineHeight = 22.sp,
        fontWeight = if (strong) FontWeight.Bold else FontWeight.Medium,
        color = if (strong) cs.primary else cs.onSurface,
        modifier = modifier.fillMaxWidth()
            .clip(shape)
            .background(cs.primary.copy(alpha = if (strong) 0.14f else 0.08f))
            .border(1.dp, cs.primary.copy(alpha = 0.4f), shape)
            .padding(horizontal = 14.dp, vertical = 12.dp),
    )
}

// ---------- 1. 하단 탭 ----------
@Composable
fun MainTabs(
    user: User,
    bands: BandRepository,
    tab: Tab,
    photoVersion: Int,
    onTab: (Tab) -> Unit,
    onAccount: () -> Unit,
    onPersonal: () -> Unit,
    onBand: () -> Unit,
    onOpenJob: (ScoreJob) -> Unit,
    onOpenWork: (Work) -> Unit,
    onShareWork: (List<Work>) -> Unit,
    onOpenBand: (Long) -> Unit,
    onAddBand: () -> Unit,
) {
    val cs = MaterialTheme.colorScheme
    Scaffold(
        containerColor = cs.background,
        bottomBar = {
            // 하단 탭이 갤럭시 홈·뒤로 버튼 줄에 가리지 않게 그 높이만큼 위로 올린다.
            // 소프트 엠보스: 떠 있는 바 하나, 고른 탭은 눌려 들어간 홈 + 주황 아이콘.
            Box(
                Modifier.fillMaxWidth().background(cs.background).windowInsetsPadding(BottomSystemBars)
                    .padding(start = 14.dp, end = 14.dp, top = 6.dp, bottom = 12.dp),
            ) {
                Row(
                    Modifier.fillMaxWidth().height(68.dp).raised(RoundedCornerShape(24.dp), cs).padding(6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Tab.entries.forEach { t ->
                        val selected = t == tab
                        Column(
                            Modifier.weight(1f).fillMaxHeight()
                                .then(if (selected) Modifier.inset(RoundedCornerShape(18.dp), cs) else Modifier.clip(RoundedCornerShape(18.dp)))
                                .selectable(selected = selected, role = Role.Tab, onClick = { onTab(t) }),
                            horizontalAlignment = Alignment.CenterHorizontally,
                            verticalArrangement = Arrangement.Center,
                        ) {
                            val running = ScoreJobs.runningCount
                            if (t == Tab.PROGRESS && running > 0) {
                                BadgedBox(badge = { Badge { Text("$running") } }) { TabIcon(t, selected) }
                            } else TabIcon(t, selected)
                            Spacer(Modifier.height(2.dp))
                            Text(
                                t.label, fontSize = 12.sp, maxLines = 1,
                                fontWeight = if (selected) FontWeight.Bold else FontWeight.Normal,
                                color = if (selected) cs.onSurface else cs.onSurfaceVariant,
                            )
                        }
                    }
                }
            }
        },
    ) { pad ->
        val inner = Modifier.padding(pad).consumeWindowInsets(pad)
        when (tab) {
            Tab.NEW -> HomeTab(user, photoVersion, inner, onAccount, onPersonal, onBand)
            Tab.PROGRESS -> ProgressTab(inner, onOpenJob, onNew = { onTab(Tab.NEW) })
            Tab.STORAGE -> StorageTab(inner, onOpenWork, onShareWork)
            Tab.BANDS -> BandListScreen(user, bands, onBack = null, onOpen = onOpenBand, onAdd = onAddBand, modifier = inner)
        }
    }
}

/** 하단 탭 아이콘. 선택 여부에 따라 색이 바뀌도록 한 가지 색으로 그린다. */
@Composable
private fun TabIcon(tab: Tab, selected: Boolean) {
    val c = if (selected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant
    Canvas(Modifier.size(24.dp)) {
        val u = size.minDimension / 24f
        val s = Stroke(width = 1.9f * u, cap = StrokeCap.Round)
        when (tab) {
            Tab.NEW -> {
                drawRoundRect(c, Offset(4 * u, 2.5f * u), Size(16 * u, 19 * u), CornerRadius(2.5f * u), style = s)
                drawLine(c, Offset(12 * u, 8 * u), Offset(12 * u, 16 * u), s.width, StrokeCap.Round)
                drawLine(c, Offset(8 * u, 12 * u), Offset(16 * u, 12 * u), s.width, StrokeCap.Round)
            }
            Tab.PROGRESS -> {
                drawCircle(c, 9 * u, Offset(12 * u, 12 * u), style = s)
                drawLine(c, Offset(12 * u, 12 * u), Offset(12 * u, 7 * u), s.width, StrokeCap.Round)
                drawLine(c, Offset(12 * u, 12 * u), Offset(15.5f * u, 14 * u), s.width, StrokeCap.Round)
            }
            Tab.STORAGE -> {
                drawRoundRect(c, Offset(3 * u, 8 * u), Size(18 * u, 13 * u), CornerRadius(2 * u), style = s)
                drawLine(c, Offset(5 * u, 4.5f * u), Offset(19 * u, 4.5f * u), s.width, StrokeCap.Round)
                drawLine(c, Offset(9 * u, 13 * u), Offset(15 * u, 13 * u), s.width, StrokeCap.Round)
            }
            Tab.BANDS -> {
                drawCircle(c, 3.2f * u, Offset(9 * u, 8 * u), style = s)
                drawArc(c, 180f, 180f, false, Offset(3 * u, 14 * u), Size(12 * u, 10 * u), style = s)
                drawCircle(c, 2.6f * u, Offset(17 * u, 9 * u), style = s)
                drawArc(c, 200f, 140f, false, Offset(13 * u, 15 * u), Size(9 * u, 8 * u), style = s)
            }
        }
    }
}

// ---------- 1-1. 홈 ----------
/**
 * 홈: 인사, 큰 제목, 큰 '새 악보 만들기' 버튼, 접어 둔 '이렇게 만들어요'.
 * (정확도 팁과 만드는 중인 곡은 홈에서 뺐다. 만드는 중인 곡은 '진행 상태' 탭과 아래 탭의 숫자로 본다.)
 */
@Composable
fun HomeTab(
    user: User,
    photoVersion: Int,
    modifier: Modifier,
    onAccount: () -> Unit,
    onPersonal: () -> Unit,
    onBand: () -> Unit,
) {
    val ctx = LocalContext.current
    val cs = MaterialTheme.colorScheme
    val photo = remember(photoVersion, user.id) { ProfileStore.load(ctx, user.id) }
    var howOpen by remember { mutableStateOf(false) }
    var guide by remember { mutableStateOf(false) }
    if (guide) OnboardingDialog(onDone = { guide = false })
    val scroll = rememberScrollState()
    // '이렇게 만들어요'를 펴면 펼친 내용이 다 보이게 맨 아래까지 저절로 내려 준다.
    LaunchedEffect(howOpen) { if (howOpen) scroll.animateScrollTo(scroll.maxValue) }

    Column(modifier.fillMaxSize().statusBarsPadding().verticalScroll(scroll).padding(24.dp)) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text(tr("${user.nickname}님, 반가워요", "Hi, ${user.nickname}"), color = cs.onSurfaceVariant,
                modifier = Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis)
            // 오른쪽 위 프로필을 누르면 내 정보(수정·화면 모드·언어·로그아웃)로 간다.
            Row(
                Modifier.raised(RoundedCornerShape(24.dp), cs, lift = 4.dp).clickable(onClick = onAccount)
                    .padding(start = 14.dp, end = 4.dp, top = 4.dp, bottom = 4.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(tr("내 정보", "Profile"), fontSize = 13.sp, color = cs.onSurfaceVariant)
                Spacer(Modifier.width(8.dp))
                Avatar(photo, user.nickname, 36.dp)
            }
        }
        Spacer(Modifier.height(20.dp))
        Text(
            tr("오늘은 어떤 곡을 연주하나요?", "What are you playing today?"),
            fontSize = 30.sp, lineHeight = 38.sp, fontWeight = FontWeight.ExtraBold, letterSpacing = (-0.6).sp,
        )
        Spacer(Modifier.height(24.dp))
        // 새 악보는 두 가지: 혼자 연습할 내 악기만 / 밴드 전원의 파트. 둘 다 주황 버튼 (2차 UAT 전 챈 결정).
        ModeButton(
            title = tr("개인 연습용", "Solo practice"),
            sub = tr("내가 연주할 악기의 악보만 받아요", "Scores just for the instruments you play"),
            primary = true, icon = { c -> PersonIcon(c) }, onClick = onPersonal,
        )
        Spacer(Modifier.height(12.dp))
        ModeButton(
            title = tr("밴드 합주용", "Band rehearsal"),
            sub = tr("우리 밴드 파트별 악보를 받아요", "A score for every part in your band"),
            primary = true, icon = { c -> BandIcon(c) }, onClick = onBand,
        )

        // 처음 쓰는 사람을 위한 순서 안내. 평소에는 접어 두고 눌러서 편다.
        Spacer(Modifier.height(16.dp))
        Column(Modifier.fillMaxWidth().card(RoundedCornerShape(18.dp), cs)) {
            Row(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(18.dp)).clickable { howOpen = !howOpen }
                    .padding(horizontal = 18.dp, vertical = 16.dp)
                    .semantics { contentDescription = if (howOpen) tr("이렇게 만들어요 접기", "Hide how it works") else tr("이렇게 만들어요 펼치기", "Show how it works") },
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(tr("이렇게 만들어요", "How it works"), fontWeight = FontWeight.Bold, fontSize = 16.sp, modifier = Modifier.weight(1f))
                Chevron(open = howOpen, color = cs.onSurfaceVariant)
            }
            if (howOpen) {
                Column(Modifier.fillMaxWidth().padding(start = 18.dp, end = 18.dp, bottom = 8.dp)) {
                    HowStep("1", tr("연습 방식과 악기 고르기", "Pick a mode and instruments"),
                        tr("혼자면 내 악기, 합주면 우리 밴드 악기를 골라요", "Your instruments, or your band's"))
                    HowStep("2", tr("곡 올리기", "Upload a song"),
                        tr("MP3·WAV·FLAC·OGG 파일을 올려요", "Upload an MP3, WAV, FLAC or OGG file"))
                    HowStep("3", tr("나만의 악보 받기", "Get your own scores"),
                        tr("고른 악기마다 악보가 나와요", "A score for each instrument you picked"), last = true)
                    TextButton(onClick = { guide = true; AppEvents.log("guide_opened") }) {
                        Text(tr("처음 안내 다시 보기", "See the intro again"), fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = cs.primary)
                    }
                }
            }
        }
        Spacer(Modifier.height(8.dp))
    }
}

/** 홈의 큰 새 악보 버튼 (개인 연습용 / 밴드 합주용, 지금은 둘 다 [primary]). [primary]면 주황 바탕. */
@Composable
private fun ModeButton(title: String, sub: String, primary: Boolean, icon: @Composable (Color) -> Unit, onClick: () -> Unit) {
    val cs = MaterialTheme.colorScheme
    val shape = RoundedCornerShape(24.dp)
    val bg = if (primary) cs.primary else cs.surface
    val fg = if (primary) cs.onPrimary else cs.onSurface
    // 소프트 엠보스: 누르는 동안 살짝 작아지고 그림자가 줄어 눌린 느낌.
    val source = remember { MutableInteractionSource() }
    val pressed by source.collectIsPressedAsState()
    val scale by animateFloatAsState(if (pressed) 0.985f else 1f, label = "mode_press")
    Column(
        Modifier.fillMaxWidth().heightIn(min = 140.dp)
            .graphicsLayer { scaleX = scale; scaleY = scale }
            .then(if (primary) Modifier.raisedPrimary(shape, cs, pressed) else Modifier.raised(shape, cs))
            .clickable(interactionSource = source, indication = ripple(color = fg), onClick = onClick)
            .semantics { contentDescription = title }
            .padding(22.dp),
        verticalArrangement = Arrangement.SpaceBetween,
    ) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.Top) {
            // 아이콘 자리는 눌려 들어간 홈, 화살표는 작게 떠 있는 동그라미.
            Box(
                Modifier.size(48.dp).inset(CircleShape, cs, bg = if (primary) lerp(cs.primary, Color.Black, 0.12f) else cs.background),
                contentAlignment = Alignment.Center,
            ) { icon(if (primary) fg else cs.primary) }
            Spacer(Modifier.weight(1f))
            Box(
                Modifier.size(40.dp).then(if (primary) Modifier.raisedPrimary(CircleShape, cs) else Modifier.raised(CircleShape, cs, lift = 4.dp)),
                contentAlignment = Alignment.Center,
            ) { Text("→", fontSize = 20.sp, fontWeight = FontWeight.Bold, color = if (primary) fg else cs.primary) }
        }
        Spacer(Modifier.height(14.dp))
        Text(title, fontSize = 24.sp, fontWeight = FontWeight.ExtraBold, color = fg, letterSpacing = (-0.4).sp)
        Spacer(Modifier.height(3.dp))
        Text(sub, fontSize = 14.sp, color = fg.copy(alpha = 0.78f), lineHeight = 19.sp)
    }
}

/** 한 사람 (개인 연습용). */
@Composable
private fun PersonIcon(color: Color) {
    Canvas(Modifier.size(26.dp)) {
        val u = size.minDimension / 24f
        val s = Stroke(width = 2f * u, cap = StrokeCap.Round)
        drawCircle(color, 4f * u, Offset(12 * u, 8 * u), style = s)
        drawArc(color, 180f, 180f, false, Offset(4.5f * u, 14 * u), Size(15 * u, 13 * u), style = s)
        // 헤드폰
        drawArc(color, 200f, 140f, false, Offset(6 * u, 2.2f * u), Size(12 * u, 12 * u), style = Stroke(1.6f * u, cap = StrokeCap.Round))
    }
}

/** 여러 사람 (밴드 합주용). */
@Composable
private fun BandIcon(color: Color) {
    Canvas(Modifier.size(26.dp)) {
        val u = size.minDimension / 24f
        val s = Stroke(width = 1.9f * u, cap = StrokeCap.Round)
        drawCircle(color, 3.2f * u, Offset(12 * u, 7.5f * u), style = s)
        drawArc(color, 180f, 180f, false, Offset(6 * u, 13 * u), Size(12 * u, 11 * u), style = s)
        drawCircle(color, 2.5f * u, Offset(4.8f * u, 10 * u), style = s)
        drawArc(color, 200f, 120f, false, Offset(0.8f * u, 15 * u), Size(8 * u, 8 * u), style = s)
        drawCircle(color, 2.5f * u, Offset(19.2f * u, 10 * u), style = s)
        drawArc(color, 220f, 120f, false, Offset(15.2f * u, 15 * u), Size(8 * u, 8 * u), style = s)
    }
}

/** 접기·펴기 화살표. 열리면 위를 본다. */
@Composable
private fun Chevron(open: Boolean, color: Color) {
    Canvas(Modifier.size(20.dp)) {
        val u = size.minDimension / 20f
        val y1 = if (open) 12.5f else 7.5f
        val y2 = if (open) 7.5f else 12.5f
        drawLine(color, Offset(5 * u, y1 * u), Offset(10 * u, y2 * u), 2f * u, StrokeCap.Round)
        drawLine(color, Offset(10 * u, y2 * u), Offset(15 * u, y1 * u), 2f * u, StrokeCap.Round)
    }
}

@Composable
private fun HowStep(no: String, title: String, sub: String, last: Boolean = false) {
    val cs = MaterialTheme.colorScheme
    Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min)) {
        // 왼쪽: 번호 원과, 다음 단계로 이어지는 선
        Column(Modifier.width(30.dp).fillMaxHeight(), horizontalAlignment = Alignment.CenterHorizontally) {
            Box(
                Modifier.size(30.dp).raisedPrimary(CircleShape, cs),
                contentAlignment = Alignment.Center,
            ) { Text(no, fontWeight = FontWeight.ExtraBold, fontSize = 14.sp, color = cs.onPrimary) }
            if (!last) {
                Box(Modifier.padding(vertical = 4.dp).width(2.dp).weight(1f).clip(RoundedCornerShape(1.dp)).background(cs.primary.copy(alpha = 0.35f)))
            }
        }
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f).padding(top = 4.dp, bottom = if (last) 6.dp else 18.dp)) {
            // 작은 폰(S22)에서 잘리지 않게 줄을 바꿔 다 보여준다.
            Text(title, fontSize = 15.sp, fontWeight = FontWeight.Bold, lineHeight = 21.sp)
            Spacer(Modifier.height(2.dp))
            Text(sub, fontSize = 14.sp, color = cs.onSurface.copy(alpha = 0.75f), lineHeight = 20.sp)
        }
    }
}

/** 경고 아이콘 (실패 팝업·카드). 둥근 삼각형 안에 느낌표. */
@Composable
fun WarnIcon(color: Color, size: androidx.compose.ui.unit.Dp) {
    Canvas(Modifier.size(size)) {
        val u = this.size.minDimension / 24f
        val s = Stroke(width = 1.9f * u, cap = StrokeCap.Round, join = androidx.compose.ui.graphics.StrokeJoin.Round)
        val tri = Path().apply {
            moveTo(12f * u, 3f * u); lineTo(22f * u, 20.5f * u); lineTo(2f * u, 20.5f * u); close()
        }
        drawPath(tri, color, style = s)
        drawLine(color, Offset(12f * u, 9.5f * u), Offset(12f * u, 14f * u), 2.1f * u, StrokeCap.Round)
        drawCircle(color, 1.25f * u, Offset(12f * u, 17.2f * u))
    }
}

/** '다시 시도'를 누를 수 있을 때까지 남은 초. 0이면 바로 누를 수 있다. 1초마다 다시 그린다. */
@Composable
fun retryCountdown(job: ScoreJob): Int {
    var now by remember { mutableStateOf(System.currentTimeMillis()) }
    LaunchedEffect(job, job.retryAt) {
        while (true) {
            now = System.currentTimeMillis()
            if (now >= job.retryAt) break
            delay(250)
        }
    }
    return ((job.retryAt - now + 999) / 1000).coerceAtLeast(0).toInt()
}

/** 개인 연습용 / 밴드 합주용 이름 (카드·보관함 줄에 붙인다). */
fun modeLabel(personal: Boolean) = if (personal) tr("개인 연습", "Solo") else tr("밴드 합주", "Band")

/** 'A · B · C'가 두 줄이 될 때 '기타 1' 같은 이름 안에서 끊기거나 다음 줄이 '·'로 시작하지 않게, '·' 뒤에서만 줄을 바꾼다. */
fun wrapAtDots(s: String) = s.replace(' ', ' ').replace("· ", "· ")

@Composable
fun BigCard(title: String, sub: String, bg: Color, fg: Color, onClick: () -> Unit) {
    val cs = MaterialTheme.colorScheme
    val shape = RoundedCornerShape(18.dp)
    Row(
        Modifier.fillMaxWidth()
            .card(shape, cs, bg = bg, line = if (bg == cs.primary) bg else cs.outlineVariant)
            .clickable(onClick = onClick)
            .padding(start = 20.dp, top = 20.dp, bottom = 20.dp, end = 16.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text(title, fontSize = 20.sp, fontWeight = FontWeight.ExtraBold, color = fg, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Spacer(Modifier.height(4.dp))
            Text(sub, fontSize = 13.sp, color = fg.copy(alpha = 0.75f), lineHeight = 18.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        Spacer(Modifier.width(12.dp))
        Box(
            Modifier.size(44.dp).inset(CircleShape, cs, bg = if (bg == cs.primary) lerp(cs.primary, Color.Black, 0.12f) else cs.background),
            contentAlignment = Alignment.Center,
        ) { Text("→", fontSize = 20.sp, fontWeight = FontWeight.Bold, color = fg) }
    }
}

@OptIn(androidx.compose.foundation.ExperimentalFoundationApi::class)
@Composable
fun WorkRow(
    w: Work,
    onClick: () -> Unit,
    onLongClick: (() -> Unit)? = null,
    /** 고르기 모드면 고른 여부, 아니면 null */
    selected: Boolean? = null,
    trailing: @Composable RowScope.() -> Unit = {},
) {
    val cs = MaterialTheme.colorScheme
    Row(
        Modifier.fillMaxWidth()
            .card(RoundedCornerShape(16.dp), cs, line = if (selected == true) cs.primary else cs.outlineVariant)
            .combinedClickable(onClick = onClick, onLongClick = onLongClick)
            .padding(start = 18.dp, top = 14.dp, bottom = 14.dp, end = 6.dp)
            .testTag("work_${w.id}"),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (selected != null) {
            Checkbox(checked = selected, onCheckedChange = null, modifier = Modifier.padding(end = 12.dp))
        }
        Column(Modifier.weight(1f)) {
            Text(w.title, fontWeight = FontWeight.SemiBold, fontSize = 16.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Spacer(Modifier.height(4.dp))
            // 개인 연습용 악보가 원곡에 없어서 AI로 만든 것이면 ✨ (2차 UAT). 채보한 것은 표시 없음.
            val ai = if (w.personal && w.aiGenerated.isNotEmpty()) "✨ " else ""
            // 악기가 많거나 고르기 모드로 폭이 줄어도 다 보이게 두 줄까지.
            Text(wrapAtDots(modeLabel(w.personal) + " · " + ai + Demo.labels(w.instruments)), fontSize = 13.sp, color = cs.onSurfaceVariant,
                lineHeight = 18.sp, maxLines = 2, overflow = TextOverflow.Ellipsis)
            Text(w.date, fontSize = 12.sp, color = cs.onSurfaceVariant)
        }
        trailing()
    }
}

// ---------- 1-2. 진행 상태 ----------
@Composable
fun ProgressTab(modifier: Modifier, onOpen: (ScoreJob) -> Unit, onNew: () -> Unit) {
    val cs = MaterialTheme.colorScheme
    val jobs = ScoreJobs.jobs
    Page(tr("진행 상태", "Progress"), onBack = null, modifier = modifier) {
        if (jobs.isEmpty()) {
            Spacer(Modifier.height(80.dp))
            Text(
                tr("만들고 있는 악보가 없어요.",
                    "Nothing in progress."),
                color = cs.onSurfaceVariant, textAlign = TextAlign.Center, modifier = Modifier.fillMaxWidth(),
            )
            Spacer(Modifier.height(20.dp))
            OutlinedButton(shape = ButtonShape, onClick = onNew, modifier = Modifier.fillMaxWidth().height(52.dp)) {
                Text(tr("홈에서 새 악보 만들기", "Make a new score from Home"))
            }
        } else {
            InfoNote(tr("다른 화면이나 앱을 봐도 계속 만들어요.\n다 되거나 문제가 생기면 알려 드려요.\n완성된 곡은 보관함에 자동으로 저장되고, 24시간 뒤 아래 목록에서 사라져요.",
                "ROCKY keeps working while you use other screens or apps.\nWe'll tell you when it's done or if something goes wrong.\nFinished songs are saved to your library automatically and leave this list after 24 hours."))
            Spacer(Modifier.height(12.dp))
            LazyColumn(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                items(jobs, key = { it.id }) { job -> JobCard(job, onOpen = { onOpen(job) }, onNew = onNew) }
                item { Spacer(Modifier.height(12.dp)) }
            }
        }
    }
}

@Composable
private fun JobCard(job: ScoreJob, onOpen: () -> Unit, onNew: () -> Unit) {
    val ctx = LocalContext.current
    val cs = MaterialTheme.colorScheme
    val p = job.progress
    // 진행률은 화면과 상관없이 ScoreJobs가 계속 올린다 (다른 탭에 있다 와도 그동안 오른 값이 보인다).
    // 인터넷이 끊기거나 실패하면 그 자리에서 멈춘다.
    val shown = job.shown
    var confirm by remember { mutableStateOf(false) }
    Column(
        Modifier.fillMaxWidth()
            .card(RoundedCornerShape(18.dp), cs)
            .border(
                BorderStroke(1.dp, when {
                    job.failed -> cs.error
                    job.done && !job.saved -> cs.primary
                    else -> Color.Transparent
                }),
                RoundedCornerShape(18.dp),
            )
            .clickable(enabled = job.done, onClick = onOpen)
            .padding(18.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(job.title, fontWeight = FontWeight.Bold, fontSize = 16.sp, maxLines = 1,
                overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
            Text(
                if (job.queued) tr("대기 중", "Waiting") else "${(shown * 100).toInt()}%",
                fontSize = if (job.queued) 15.sp else 20.sp, fontWeight = FontWeight.Bold,
                color = if (job.queued) cs.onSurfaceVariant else cs.primary,
            )
        }
        Text(wrapAtDots(modeLabel(job.personal) + " · " + Demo.labels(job.lineup)), fontSize = 12.sp, color = cs.onSurfaceVariant,
            lineHeight = 17.sp, maxLines = 2, overflow = TextOverflow.Ellipsis)
        Spacer(Modifier.height(10.dp))
        // 진행 막대: 눌린 홈 안에 쨍한 주황 막대가 차오른다.
        Box(Modifier.fillMaxWidth().height(12.dp).inset(RoundedCornerShape(6.dp), cs).padding(2.dp)) {
            if (shown > 0f) Box(
                Modifier.fillMaxWidth(shown).height(8.dp)
                    .raisedPrimary(RoundedCornerShape(4.dp), cs, color = if (job.failed) cs.error else cs.primary),
            )
        }
        Spacer(Modifier.height(10.dp))
        val err = job.error
        val cancelError = job.cancelError
        if (cancelError != null) {
            Text(cancelError, fontSize = 13.sp, color = cs.error)
            Spacer(Modifier.height(8.dp))
        }
        if (err != null) {
            // 이 카드에 남는 실패: 이 곡 그대로 다시 시도할 수 있는 것, 그리고 인터넷이 끊겨 취소된 곡.
            // (나머지는 목록에서 빠지고 팝업으로 알린다.)
            Row(verticalAlignment = Alignment.CenterVertically) {
                WarnIcon(cs.error, 18.dp)
                Spacer(Modifier.width(6.dp))
                Text(
                    if (job.offline) tr("인터넷이 끊겨서 취소됐어요", "Cancelled: you went offline")
                    else tr("악보를 만들지 못했어요", "Couldn't make the scores"),
                    fontWeight = FontWeight.Bold, color = cs.error, fontSize = 14.sp,
                )
            }
            Spacer(Modifier.height(2.dp))
            Text(err, fontSize = 13.sp, color = cs.onSurface, lineHeight = 18.sp)
            if (job.offline) {
                Spacer(Modifier.height(8.dp))
                Button(
                    shape = ButtonShape, onClick = onNew,
                    modifier = Modifier.fillMaxWidth().height(44.dp), contentPadding = TightButtonPadding,
                ) { Text(tr("홈에서 다시 만들기", "Start again from Home"), fontSize = 14.sp, maxLines = 1) }
            }
            if (job.retryable) {
                val wait = retryCountdown(job)
                Spacer(Modifier.height(8.dp))
                Button(
                    shape = ButtonShape, onClick = { ScoreJobs.retry(ctx, job) }, enabled = wait == 0,
                    modifier = Modifier.fillMaxWidth().height(44.dp), contentPadding = TightButtonPadding,
                ) {
                    Text(if (wait > 0) tr("${wait}초 뒤 다시 시도할 수 있어요", "Retry in ${wait}s") else tr("다시 시도", "Retry"), fontSize = 14.sp, maxLines = 1)
                }
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                when {
                    err != null -> ""
                    job.done && job.saved -> tr("완료 · 보관함에 저장됨 →", "Done · saved to library →")
                    job.done -> tr("눌러서 악보 보기 →", "Tap to open →")
                    job.phase != null -> job.phase!!
                    p == null -> tr("준비 중", "Getting ready")
                    else -> "${p.stage.index}/${Stage.entries.size} ${p.stage.title}"
                },
                fontSize = 13.sp, fontWeight = if (job.done) FontWeight.Bold else FontWeight.Normal,
                color = if (job.done && !job.saved) cs.primary else cs.onSurface,
                maxLines = 1, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f),
            )
            if (!job.done && err == null && job.phase == null) {
                Text(formatEta(p?.etaSec), fontSize = 12.sp, color = cs.onSurfaceVariant, maxLines = 1)
            }
            TextButton(onClick = { confirm = true }, enabled = !job.cancelling) {
                Text(
                    when {
                        job.cancelling -> tr("멈추는 중", "Stopping")
                        job.done || job.failed -> tr("지우기", "Remove")
                        else -> tr("멈추기", "Stop")
                    },
                    fontSize = 13.sp, color = cs.onSurfaceVariant,
                )
            }
        }
    }
    if (confirm) {
        val finishedOrFailed = job.done || job.failed
        AlertDialog(
            onDismissRequest = { confirm = false },
            title = { Text(if (finishedOrFailed) tr("목록에서 지울까요?", "Remove from the list?") else tr("악보 만들기를 멈출까요?", "Stop making these scores?")) },
            text = {
                Text(
                    when {
                        job.failed -> tr("목록에서 지워져요.\n다시 만들려면 홈에서 새 악보를 만들어 주세요.", "It's removed here and on the server.\nTo try again, start a new score.")
                        !job.done -> tr("지금까지 만든 내용은 사라져요.", "Progress so far will be lost.")
                        job.saved -> tr("보관함의 악보는 남아요.", "Saved scores stay in your library.")
                        else -> tr(
                            "저장하지 않은 악보라 서버의 파일도 지워지고 다시 볼 수 없어요.",
                            "Not saved, so the files on the server go too. You can't open it again.",
                        )
                    }
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    confirm = false
                    // 완성·실패한 카드는 목록에서 지운다 (저장하지 않은 결과는 서버 파일도). 만드는 중이면 서버 작업을 멈춘다.
                    ScoreJobs.cancel(ctx, job)
                }) {
                    Text(if (finishedOrFailed) tr("지우기", "Remove") else tr("멈추기", "Stop"), color = MaterialTheme.colorScheme.error)
                }
            },
            dismissButton = {
                TextButton(onClick = { confirm = false }) {
                    Text(if (finishedOrFailed) tr("닫기", "Close") else tr("계속 만들기", "Keep going"))
                }
            },
        )
    }
}

// ---------- 1-3. 보관함 ----------
@Composable
fun StorageTab(modifier: Modifier, onOpen: (Work) -> Unit, onShare: (List<Work>) -> Unit) {
    val ctx = LocalContext.current
    val cs = MaterialTheme.colorScheme
    var works by remember { mutableStateOf(WorkStore.load(ctx)) }
    var renaming by remember { mutableStateOf<Work?>(null) }
    val bands = remember { Backend.bands(ctx) }
    val scope = androidx.compose.runtime.rememberCoroutineScope()
    val folders = remember(ctx, scope) { LibraryFolders(ctx, scope) }
    val visible = folders.filter(works)
    LaunchedEffect(folders) { folders.request() }

    // 지난번에 서버에 연결되지 않아 못 지운 악보가 있으면 다시 지운다.
    LaunchedEffect(Unit) {
        ServerCleanup.retryPending(ctx)
        RatingStore.sendPending(ctx)   // 인터넷이 안 돼서 못 보낸 별점도 다시 보낸다
        // 다른 폰에서 저장·삭제한 곡도 보이게 서버 보관함과 맞춘다 (서버에 닿지 않으면 폰 목록 그대로).
        if (runCatching { LibrarySync.sync(ctx) }.getOrDefault(false)) works = WorkStore.load(ctx)
    }

    // 고르기 모드: 오른쪽 위 '선택'을 누르거나 곡을 꾹 누르면 켜진다. 고른 곡은 아래에서 삭제하거나 밴드에 공유한다.
    var selecting by remember { mutableStateOf(false) }
    var picked by remember { mutableStateOf(emptySet<Long>()) }
    // 지울 곡들 (고르기 모드의 여러 곡, 또는 ⋮ 메뉴의 한 곡). null이면 확인 창을 닫은 상태.
    var deleting by remember { mutableStateOf<List<Work>?>(null) }
    fun stopSelecting() { selecting = false; picked = emptySet() }
    BackHandler(enabled = selecting) { stopSelecting() }
    BackHandler(enabled = !selecting && folders.active != null) { folders.active = null }
    FolderDialogs(folders) { stopSelecting() }
    val chosen = works.filter { it.id in picked }
    val shareable = chosen.filter { !it.personal }

    Page(
        if (selecting) tr("${picked.size}곡 선택", "${picked.size} selected") else tr("보관함", "Library"),
        onBack = null, modifier = modifier,
        actions = {
            if (!selecting) TextButton(
                onClick = { folders.editing = ScoreFolder(0, "", emptySet()) },
                enabled = !folders.busy, modifier = Modifier.testTag("library_new_folder")
            ) { Text(tr("＋ 새 폴더", "＋ New folder"), fontWeight = FontWeight.Bold) }
            if (visible.isNotEmpty() || selecting) TextButton(onClick = { if (selecting) stopSelecting() else selecting = true }, modifier = Modifier.testTag("library_select")) {
                Text(if (selecting) tr("취소", "Cancel") else tr("선택", "Select"), fontWeight = FontWeight.SemiBold)
            }
        },
        bottom = if (!selecting) null else ({
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(
                    shape = ButtonShape, onClick = { deleting = chosen }, enabled = picked.isNotEmpty(),
                    modifier = Modifier.weight(1f).height(52.dp).testTag("library_delete"), contentPadding = TightButtonPadding,
                ) { Text(tr("삭제", "Delete"), color = if (picked.isNotEmpty()) cs.error else cs.onSurfaceVariant, maxLines = 1) }
                if (folders.folders.isNotEmpty()) OutlinedButton(
                    onClick = { folders.moving = chosen.map { it.id } }, enabled = chosen.isNotEmpty(),
                    modifier = Modifier.weight(1f).height(52.dp).testTag("library_move"), contentPadding = TightButtonPadding,
                ) { Text(tr("이동", "Move")) }
                Button(
                    shape = ButtonShape, onClick = { onShare(shareable); stopSelecting() }, enabled = shareable.isNotEmpty(),
                    modifier = Modifier.weight(1f).height(52.dp).testTag("library_share"), contentPadding = TightButtonPadding,
                ) { Text(tr("밴드 공유", "Share"), maxLines = 1) }
            }
        }),
    ) {
        FolderStrip(folders, works, selecting)
        if (visible.isEmpty() && works.isNotEmpty()) {
            Text(tr("이 폴더에 악보가 없어요.", "No scores in this folder."), modifier = Modifier.padding(top = 32.dp))
            TextButton(onClick = { folders.active = null }) {
                Text(tr("전체에서 악보 선택하기", "Choose from all scores"))
            }
        } else if (works.isEmpty()) {
            Spacer(Modifier.height(80.dp))
            Text(
                tr("저장한 악보가 없어요.\n악보가 다 만들어지면 여기에 저장돼요.",
                    "No saved scores yet.\nFinished scores are saved here."),
                color = cs.onSurfaceVariant, textAlign = TextAlign.Center, lineHeight = 22.sp,
                modifier = Modifier.fillMaxWidth(),
            )
        } else {
            if (selecting && chosen.size != shareable.size) {
                Text(tr("개인 연습용 악보는 밴드에 공유되지 않아요.", "Solo practice scores aren't shared with bands."),
                    fontSize = 13.sp, color = cs.onSurfaceVariant)
                Spacer(Modifier.height(8.dp))
            }
            LazyColumn(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                items(visible, key = { it.id }) { w ->
                    val on = w.id in picked
                    fun toggle() { picked = if (on) picked - w.id else picked + w.id }
                    WorkRow(
                        w,
                        onClick = { if (selecting) toggle() else onOpen(w) },
                        onLongClick = { if (!selecting) { selecting = true; picked = setOf(w.id) } else toggle() },
                        selected = if (selecting) on else null,
                    ) {
                        // 줄 옆 ⋮: 이름 바꾸기 / 삭제 / 밴드에 공유 (2차 UAT). 여러 곡은 '선택'에서.
                        if (!selecting) Box {
                            var menu by remember { mutableStateOf(false) }
                            TextButton(onClick = { menu = true }, modifier = Modifier.testTag("work_menu_${w.id}")) {
                                Text("⋮", fontSize = 20.sp, color = cs.onSurfaceVariant,
                                    modifier = Modifier.semantics { contentDescription = tr("메뉴", "Menu") })
                            }
                            DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                                DropdownMenuItem(
                                    text = { Text(tr("이름 바꾸기", "Rename")) },
                                    onClick = { menu = false; renaming = w },
                                )
                                if (folders.folders.isNotEmpty()) DropdownMenuItem(
                                    text = { Text(tr("폴더로 이동", "Move to folder")) },
                                    onClick = { menu = false; folders.moving = listOf(w.id) },
                                )
                                DropdownMenuItem(
                                    text = { Text(tr("삭제", "Delete"), color = cs.error) },
                                    onClick = { menu = false; deleting = listOf(w) },
                                )
                                DropdownMenuItem(
                                    text = {
                                        Column {
                                            Text(tr("밴드에 공유", "Share with band"))
                                            if (w.personal) Text(tr("개인 연습용은 공유할 수 없어요", "Solo practice can't be shared"),
                                                fontSize = 12.sp, color = cs.onSurfaceVariant)
                                        }
                                    },
                                    enabled = !w.personal,
                                    onClick = { menu = false; onShare(listOf(w)) },
                                )
                            }
                        }
                    }
                }
                item { Spacer(Modifier.height(12.dp)) }
            }
        }
    }

    deleting?.let { targets ->
        AlertDialog(
            onDismissRequest = { deleting = null },
            title = {
                Text(if (targets.size == 1) tr("'${targets[0].title}'을(를) 삭제할까요?", "Delete '${targets[0].title}'?")
                    else tr("${targets.size}곡을 보관함에서 삭제할까요?", "Delete ${targets.size} scores?"))
            },
            text = {
                Text(tr("이 폰과 서버의 악보 파일이 함께 지워지고, 되돌릴 수 없어요.\n밴드에 공유한 악보는 밴드에 그대로 남아요.",
                    "Files on this phone and the server are deleted for good.\nScores shared with a band stay in the band."))
            },
            confirmButton = {
                TextButton(onClick = {
                    targets.forEach { w ->
                        WorkStore.remove(ctx, w.id)
                        // 진행 상태 목록에 남아 있으면 같이 빼고, 폰과 서버의 결과 파일을 지운다 (공유한 악보는 남긴다).
                        ScoreJobs.find(w.id)?.let { ScoreJobs.remove(it) }
                        ServerCleanup.deleteWork(ctx, w.id)
                    }
                    works = WorkStore.load(ctx); deleting = null; stopSelecting()
                    showMessage(ctx, tr("삭제했어요", "Deleted"))
                }) { Text(tr("삭제", "Delete"), color = cs.error) }
            },
            dismissButton = { TextButton(onClick = { deleting = null }) { Text(tr("취소", "Cancel")) } },
        )
    }

    renaming?.let { w ->
        TextInputDialog(
            title = tr("이름 바꾸기", "Rename"), initial = w.title, label = tr("악보 이름", "Score name"), maxLength = 60,
            onDismiss = { renaming = null },
            onConfirm = { t ->
                WorkStore.rename(ctx, w.id, t)
                // 내가 밴드에 공유한 같은 악보의 이름도 함께 바꾼다.
                AuthRepository.currentUserId(ctx)?.let { uid -> scope.launch { bands.renameMyWork(uid, w.id, t) } }
                works = WorkStore.load(ctx)
                renaming = null
                showMessage(ctx, tr("이름을 바꿨어요", "Renamed"))
            },
        )
    }
}

// ---------- 3. 곡 올리기 ----------

/** 곡 이름 최대 글자 수 (보관함 이름 바꾸기와 같다). 일본어·한자·이모티콘도 한 글자로 센다. */
const val TITLE_MAX = 60

/** 곡 이름을 [TITLE_MAX]자까지 자른다. 글자(코드 포인트) 단위라 한자·이모티콘이 반으로 잘리지 않는다. */
fun limitTitle(s: String): String =
    if (s.codePointCount(0, s.length) <= TITLE_MAX) s else s.substring(0, s.offsetByCodePoints(0, TITLE_MAX))

/**
 * 2단계(마지막): 곡 파일을 고르고, 곡 이름을 확인한 뒤 바로 악보 만들기를 시작한다.
 * 원곡 악기는 묻지 않는다 (모델이 곡을 듣고 판단).
 */
@Composable
fun UploadScreen(onBack: () -> Unit, onStart: (title: String, audio: AudioFile) -> Unit) {
    val ctx = LocalContext.current
    val cs = MaterialTheme.colorScheme
    var picked by remember { mutableStateOf<String?>(null) }
    // 곡 이름. 파일 이름으로 채우고 사용자가 고칠 수 있다 (한국어·영어·일본어·중국어 등 어떤 글자든).
    var title by remember { mutableStateOf("") }
    // 고른 음원 파일.
    var audio by remember { mutableStateOf<AudioFile?>(null) }
    // 고른 파일을 확인하는 중 / 확인해 보니 문제가 있는 파일
    var checking by remember { mutableStateOf(false) }
    var problem by remember { mutableStateOf<AudioCheck.Result?>(null) }
    val scope = rememberCoroutineScope()
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri: Uri? ->
        if (uri != null) {
            val name = fileName(ctx, uri)
            if (!isSupportedAudio(name)) {
                AppEvents.log("file_rejected", props = mapOf("reason" to "unsupported", "format" to audioFormat(name)))
                showMessage(ctx, tr("MP3·WAV·FLAC·OGG 파일만 고를 수 있어요", "Please pick an MP3, WAV, FLAC or OGG file"), long = true)
                return@rememberLauncherForActivityResult
            }
            checking = true
            scope.launch {
                // 깨진 파일·30초 이하는 서버에 보내기 전에 바로 알린다.
                val result = withContext(Dispatchers.IO) { AudioCheck.check(ctx, uri) }
                checking = false
                if (result !is AudioCheck.Result.Ok) {
                    AppEvents.log("file_rejected", props = mapOf(
                        "reason" to if (result is AudioCheck.Result.TooShort) "too_short" else "damaged",
                        "format" to audioFormat(name),
                    ) + ((result as? AudioCheck.Result.TooShort)?.let { mapOf("duration" to it.seconds) } ?: emptyMap()))
                    problem = result
                    return@launch
                }
                AppEvents.log("file_picked", props = mapOf("format" to audioFormat(name), "duration" to result.seconds))
                // '다시 시도'에서 같은 파일을 다시 올릴 수 있게 읽기 권한을 계속 갖고 있는다.
                runCatching { ctx.contentResolver.takePersistableUriPermission(uri, android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION) }
                picked = displayName(ctx, uri)
                audio = AudioFile(uri, name)
                title = limitTitle(picked.orEmpty().trim())
            }
        }
    }
    problem?.let { r ->
        AlertDialog(
            onDismissRequest = { problem = null },
            icon = { Text("⚠️", fontSize = 26.sp) },
            title = {
                Text(if (r is AudioCheck.Result.TooShort) tr("곡이 너무 짧아요", "The song is too short") else tr("이 파일은 열 수 없어요", "Can't open this file"))
            },
            text = {
                Text(
                    if (r is AudioCheck.Result.TooShort) tr("${r.seconds}초짜리 파일이에요.\n30초가 넘는 곡을 골라 주세요.", "This file is ${r.seconds} seconds long.\nPlease pick a song longer than 30 seconds.")
                    else tr("음원 파일이 아니거나 깨진 파일이에요.\n파일을 다시 확인하고 다른 파일을 골라 주세요.", "It isn't a real audio file or the file is damaged.\nPlease check the file and pick another one."),
                )
            },
            confirmButton = {
                TextButton(onClick = { problem = null; AppEvents.pickerOpened(); launcher.launch(PICK_TYPES) }) { Text(tr("다른 곡 고르기", "Pick another song")) }
            },
            dismissButton = { TextButton(onClick = { problem = null }) { Text(tr("닫기", "Close")) } },
        )
    }
    val shape = RoundedCornerShape(24.dp)
    val ready = audio != null && title.isNotBlank()
    Page(tr("2 / 2단계", "Step 2 of 2"), onBack, actions = { StepBars(2) }, bottom = {
        Button(shape = ButtonShape,
            onClick = { val a = audio; if (a != null && title.isNotBlank()) onStart(title.trim(), a) }, enabled = ready,
            modifier = Modifier.fillMaxWidth().height(56.dp),
        ) {
            Text(
                when {
                    audio == null -> tr("곡을 먼저 골라주세요", "Pick a song first")
                    title.isBlank() -> tr("곡 이름을 적어 주세요", "Type the song name")
                    else -> tr("악보 만들기 시작", "Make my scores")
                },
                fontSize = 17.sp, fontWeight = FontWeight.Bold,
            )
        }
    }) {
        Column(Modifier.verticalScroll(rememberScrollState())) {
            Text(tr("곡을 골라주세요", "Pick a song"), fontSize = 28.sp, fontWeight = FontWeight.Bold, lineHeight = 36.sp)
            Spacer(Modifier.height(8.dp))
            Text(tr("MP3 · WAV · FLAC · OGG 파일 · 원곡 악기는 ROCKY가 들어 보고 알아서 판단해요", "MP3, WAV, FLAC or OGG · ROCKY works out the song's instruments"), color = cs.onSurfaceVariant, lineHeight = 22.sp)
            Spacer(Modifier.height(20.dp))
            Column(
                // 파일 고르는 자리는 눌린 홈, 고르면 주황 테두리.
                Modifier.fillMaxWidth().height(170.dp)
                    .inset(shape, cs)
                    .then(if (picked == null) Modifier else Modifier.border(BorderStroke(2.dp, cs.primary), shape))
                    .clickable { AppEvents.pickerOpened(); launcher.launch(PICK_TYPES) }
                    .padding(20.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center,
            ) {
                Text(if (picked == null) "＋" else "♪", fontSize = 44.sp, color = cs.primary)
                Spacer(Modifier.height(8.dp))
                Text(
                    if (checking) tr("파일 확인 중…", "Checking the file…") else picked ?: tr("파일 선택", "Choose a file"),
                    fontWeight = FontWeight.Bold, textAlign = TextAlign.Center, maxLines = 2, overflow = TextOverflow.Ellipsis,
                    color = if (picked == null) cs.onSurfaceVariant else cs.onSurface,
                )
                if (picked != null) Text(tr("눌러서 바꾸기", "Tap to change"), fontSize = 14.sp, color = cs.onSurface)
            }
            if (audio != null) {
                Spacer(Modifier.height(16.dp))
                OutlinedTextField(
                    value = title, onValueChange = { title = limitTitle(it) },
                    label = { Text(tr("곡 이름", "Song name")) },
                    singleLine = true,
                    supportingText = { Text(tr("보관함과 밴드에 이 이름으로 보여요 · 어떤 언어든 돼요", "Shown in your library and band · any language")) },
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
                    modifier = Modifier.fillMaxWidth(),
                )
            }
            Spacer(Modifier.height(16.dp))
            // 밴드 곡이 아니어도 올릴 수는 있다. 결과가 좋지 않을 수 있다는 것만 미리 알린다.
            Column(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp))
                    .background(cs.secondary.copy(alpha = 0.14f)).padding(16.dp),
            ) {
                Text(tr("밴드 곡일수록 정확해요", "Band songs work best"), fontWeight = FontWeight.Bold, color = cs.secondary)
                Spacer(Modifier.height(4.dp))
                Text(
                    tr("오케스트라·독주·전자음악은 부정확할 수 있어요.",
                        "Orchestral, solo or electronic music may be less accurate."),
                    fontSize = 13.sp, color = cs.onSurfaceVariant, lineHeight = 19.sp,
                )
            }
            Spacer(Modifier.height(24.dp))
        }
    }
}

