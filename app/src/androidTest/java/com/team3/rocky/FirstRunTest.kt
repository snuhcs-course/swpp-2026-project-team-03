// AI-generated with Claude Code, 2026-11-13
package com.team3.rocky

import android.content.Context
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** 처음 켤 때: 약관 화면·안내 없이 로그인 화면이 나온다. 약관 동의는 회원가입·로그인 때 기록하고, 안내는 처음 로그인했을 때 뜬다. */
@RunWith(AndroidJUnit4::class)
class FirstRunTest {
    private val ctx = ApplicationProvider.getApplicationContext<Context>()

    init {
        com.team3.rocky.server.Backend.local = true
        ctx.getSharedPreferences("rocky_first_run", Context.MODE_PRIVATE).edit().clear().commit()
        ctx.getSharedPreferences("rocky_session", Context.MODE_PRIVATE).edit().clear().commit()
        FirstRun.guideShownThisRun = false
    }

    @get:Rule val rule = createAndroidComposeRule<MainActivity>()

    @Test fun startsAtLoginWithoutTermsOrGuide() {
        rule.waitUntil(5_000) { rule.onAllNodes(hasText("이메일로 회원가입")).fetchSemanticsNodes().isNotEmpty() }
        rule.onNodeWithText("동의하고 시작하기").assertDoesNotExist()
        rule.onNodeWithText("연습 방식과 악기를 골라요").assertDoesNotExist()
        assertFalse(FirstRun.termsAgreed(ctx))
        assertFalse(FirstRun.guideOff(ctx))
    }

    @Test fun signInRecordsAgreement() {
        assertFalse(FirstRun.termsAgreed(ctx))
        FirstRun.agreedBySignIn(ctx)
        assertTrue(FirstRun.termsAgreed(ctx))
        assertTrue(com.team3.rocky.telemetry.AppEvents.consented)
    }
}
