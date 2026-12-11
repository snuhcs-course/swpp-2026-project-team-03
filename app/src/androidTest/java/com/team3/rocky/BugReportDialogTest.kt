// AI-generated with Claude Code, 2026-12-11
package com.team3.rocky

import android.content.Context
import android.os.Looper
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.team3.rocky.server.ServerSettings
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * '문제 신고하기' 대화상자 (US-18): 필수 칸을 채워야 보낼 수 있고, 취소하면 닫히고,
 * 보내지 못하면 쓴 내용을 둔 채 열려 있다 (AC-18-2).
 */
@RunWith(AndroidJUnit4::class)
class BugReportDialogTest {
    @get:Rule val rule = createComposeRule()
    private val ctx = ApplicationProvider.getApplicationContext<Context>()
    private val prefs get() = ctx.getSharedPreferences("rocky_server", Context.MODE_PRIVATE)
    private var savedUrl: String? = null
    private var savedKey: String? = null
    private var dismissed = 0

    @Before fun setUp() {
        // 화면의 코루틴이 테스트 스레드에서 돌아서, 거기서 띄우는 Toast에 Looper가 필요하다 (앱에서는 메인 스레드).
        if (Looper.myLooper() == null) Looper.prepare()
        AppSettings.setLang(ctx, Lang.KO)
        savedUrl = prefs.getString("url", null)
        savedKey = prefs.getString("key", null)
        // 닫힌 포트: 보내기가 바로 실패한다.
        ServerSettings.save(ctx, "http://127.0.0.1:9", "")
        rule.setContent {
            RockyTheme { BugReportDialog(screen = "result", jobId = "0123456789ab", onDismiss = { dismissed++ }) }
        }
    }

    @After fun restore() {
        prefs.edit().apply {
            if (savedUrl == null) remove("url") else putString("url", savedUrl)
            if (savedKey == null) remove("key") else putString("key", savedKey)
        }.commit()
    }

    @Test fun sendNeedsWhatHappened() {
        rule.onNodeWithTag("bug_send").assertIsNotEnabled()
        rule.onNodeWithTag("bug_steps").performTextInput("악보를 넘기다가")
        rule.onNodeWithTag("bug_send").assertIsNotEnabled()
        rule.onNodeWithTag("bug_what").performTextInput("화면이 멈췄어요")
        rule.onNodeWithTag("bug_send").assertIsEnabled()
    }

    @Test fun cancelCloses() {
        rule.onNodeWithText("취소").performClick()
        rule.runOnIdle { assertEquals(1, dismissed) }
    }

    @Test fun failedSendKeepsTheDialogAndTheText() {
        rule.onNodeWithTag("bug_what").performTextInput("공유한 악보가 안 보여요")
        rule.onNodeWithTag("bug_send").performClick()
        rule.waitUntil(10_000) {   // '보내는 중…'이 끝나면 다시 '보내기'
            rule.onAllNodes(hasText("보내기")).fetchSemanticsNodes().size == 1
        }
        rule.onNodeWithTag("bug_send").assertIsEnabled()
        rule.onNodeWithText("공유한 악보가 안 보여요").assertExists()
        rule.runOnIdle { assertEquals(0, dismissed) }
    }

    @Test fun reportTrimsAndCapsTheText() {
        val r = bugReportOf("  멈춤  ", "x".repeat(BUG_TEXT_MAX + 10), "c".repeat(BUG_CONTACT_MAX + 1), "account", null)
        assertEquals("멈춤", r.what)
        assertEquals(BUG_TEXT_MAX, r.steps.length)
        assertEquals(BUG_CONTACT_MAX, r.contact.length)
        assertEquals("account", r.screen)
        assertTrue(r.os.startsWith("Android "))
        assertFalse(r.device.isBlank())
    }
}
