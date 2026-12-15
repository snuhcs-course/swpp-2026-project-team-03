package com.team3.rocky

import android.content.Context
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.team3.rocky.auth.AuthRepository
import com.team3.rocky.auth.AuthResult
import com.team3.rocky.auth.SignUpForm
import com.team3.rocky.auth.UserDatabase
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** 사용 안내는 처음 로그인해서 홈에 들어왔을 때 한 번 뜨고, 닫으면 다시 저절로 뜨지 않는다. */
@RunWith(AndroidJUnit4::class)
class GuideAfterLoginTest {
    private val ctx = ApplicationProvider.getApplicationContext<Context>()

    init {
        com.team3.rocky.server.Backend.local = true
        ctx.deleteDatabase(UserDatabase.DB_NAME)
        ctx.getSharedPreferences("rocky_first_run", Context.MODE_PRIVATE).edit().clear().commit()
        ctx.getSharedPreferences("rocky_session", Context.MODE_PRIVATE).edit().clear().commit()
        FirstRun.guideShownThisRun = false
        val form = SignUpForm(
            email = "guide@snu.ac.kr", password = "band2026", passwordConfirm = "band2026",
            nickname = "안내", instruments = setOf("guitar"),
            over14 = true, agreeTerms = true, agreePrivacy = true,
        )
        runBlocking { assertTrue(AuthRepository(ctx).signUp(form) is AuthResult.Success) }
    }

    @get:Rule val rule = createAndroidComposeRule<MainActivity>()

    @Test fun guideOpensOnHomeAfterSignIn() {
        rule.waitUntil(5_000) { rule.onAllNodes(hasText("연습 방식과 악기를 골라요")).fetchSemanticsNodes().isNotEmpty() }
        rule.onNodeWithText("건너뛰기").performClick()
        assertTrue(FirstRun.guideOff(ctx))
    }
}
