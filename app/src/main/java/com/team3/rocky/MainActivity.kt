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
    // RockyTheme만 고정하면 팝업·튜토리얼(Dialog)·Toast는 새 창이라 휴대폰 글자 크기를 다시 따라가므로,
    // 화면 전체의 설정(Context)에서 고정한다.
    override fun attachBaseContext(newBase: Context) {
        val config = Configuration(newBase.resources.configuration).apply { fontScale = TEXT_SCALE }
        super.attachBaseContext(newBase.createConfigurationContext(config))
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
