package com.team3.rocky

import android.content.Context
import android.content.res.Configuration
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.LocalOverscrollFactory
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.SideEffect
import androidx.core.view.WindowCompat
import com.team3.rocky.progress.ScoreJobs
import com.team3.rocky.telemetry.AppEvents
import com.team3.rocky.telemetry.CrashReports

class MainActivity : ComponentActivity() {
    // 글자 크기를 휴대폰 설정과 상관없이 TEXT_SCALE로 고정한다 (#105).
    // RockyTheme만 고정하면 팝업·튜토리얼(Dialog)은 새 창이라 휴대폰 글자 크기를 다시 따라가므로,
    // 화면 전체의 설정(Context)에서 고정한다. 글자 크기만 담은 설정을 넘겨, 화면 크기·밀도 등 나머지는
    // 휴대폰 설정을 그대로 따른다 (전체를 복사하면 그 값들까지 고정된다).
    // Toast와 휴대폰 알림은 시스템이 그려서 이 설정과 상관없이 휴대폰 글자 크기를 따른다.
    override fun attachBaseContext(newBase: Context) {
        val fontOnly = Configuration().apply { fontScale = TEXT_SCALE }
        super.attachBaseContext(newBase.createConfigurationContext(fontOnly))
    }

    // 앱을 보고 있는지. 안 보는 동안 악보 만들기가 멈추면 휴대폰 알림으로 알린다 (progress/JobNotifier).
    override fun onStart() {
        super.onStart()
        ScoreJobs.appVisible = true
        AppEvents.appShown()
    }
    override fun onStop() {
        ScoreJobs.appVisible = false
        AppEvents.appHidden(ScoreJobs.jobs.filter { !it.done && !it.failed }.map { it.serverId })
        super.onStop()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        AppSettings.load(this)
        // 약관 동의(회원가입·로그인) 전에는 앱 사용 기록을 모으지 않는다.
        AppEvents.consented = FirstRun.termsAgreed(this)
        AppEvents.start(this)
        CrashReports.start()
        CrashReports.consent(FirstRun.termsAgreed(this))
        // 인터넷이 끊기면 만들고 있는 곡을 바로 취소한다 (2차 UAT).
        ScoreJobs.watchNetwork(this)
        ScoreJobs.keepPruning()
        setContent {
            val dark = AppSettings.dark
            // 상태 표시줄 글자색을 화면 모드에 맞춘다.
            SideEffect {
                WindowCompat.getInsetsController(window, window.decorView).apply {
                    isAppearanceLightStatusBars = !dark
                    isAppearanceLightNavigationBars = !dark
                }
            }
            RockyTheme(dark) {
                // 화면 끝에서 더 당길 때 화면이 늘어나는 효과를 끈다.
                CompositionLocalProvider(LocalOverscrollFactory provides null) {
                    RockyApp()
                }
            }
        }
    }
}
