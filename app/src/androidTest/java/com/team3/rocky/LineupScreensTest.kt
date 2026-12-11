// AI-generated with Claude Code, 2026-12-11
package com.team3.rocky

import android.content.Context
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.After
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * 1단계 악기 고르기 화면 (US-01, US-16): 개인 연습용(한 종류만, 기타 1~2대)과 밴드 합주용 무대
 * (기타 2는 기타 1 다음에만). 화면이 부르는 콜백을 Demo의 규칙으로 이어서, 화면과 규칙을 같이 본다.
 */
@RunWith(AndroidJUnit4::class)
class LineupScreensTest {
    @get:Rule val rule = createComposeRule()
    private var picked by mutableStateOf(emptySet<String>())
    private var next = 0

    private val ctx = ApplicationProvider.getApplicationContext<Context>()
    private val savedLang = AppSettings.lang

    @Before fun korean() { AppSettings.setLang(ctx, Lang.KO) }

    @After fun restoreLang() { AppSettings.setLang(ctx, savedLang) }   // 다른 테스트가 보는 언어를 바꿔 두지 않는다

    private fun personal() = rule.setContent {
        RockyTheme {
            PersonalPickScreen(
                picked = picked,
                onToggle = { picked = Demo.soloPick(picked, it) },
                onGuitars = { picked = Demo.setGuitarCount(picked, it) },
                onBack = {},
                onNext = { next++ },
            )
        }
    }

    private fun band() = rule.setContent {
        RockyTheme { BandStageScreen(lineup = picked, onChange = { picked = it }, onBack = {}, onNext = { next++ }) }
    }

    private fun tile(name: String) = rule.onNode(hasText(name) and hasClickAction())

    @Test fun personalPicksOneInstrument() {
        personal()
        rule.onNodeWithText("악기를 골라 주세요").assertIsNotEnabled()
        tile("드럼").performClick()
        rule.runOnIdle { assertEquals(setOf("drums"), picked) }
        tile("베이스").performClick()                     // 다른 악기를 누르면 그 악기로 바뀐다
        rule.runOnIdle { assertEquals(setOf("bass"), picked) }
        rule.onNodeWithText("다음").assertIsEnabled().performClick()
        rule.runOnIdle { assertEquals(1, next) }
        tile("베이스").performClick()                     // 다시 누르면 비운다
        rule.runOnIdle { assertEquals(emptySet<String>(), picked) }
    }

    @Test fun personalGuitarCountAndNotes() {
        personal()
        tile("기타").performClick()
        rule.runOnIdle { assertEquals(setOf("guitar"), picked) }
        rule.onNodeWithText(Demo.guitarNote(1)!!).assertExists()
        rule.onNodeWithContentDescription("기타 늘리기").performClick()
        rule.runOnIdle { assertEquals(2, Demo.guitarCount(picked)) }
        rule.onNodeWithText(Demo.guitarNote(2)!!).assertExists()
        rule.onNodeWithContentDescription("기타 늘리기").assertIsNotEnabled()   // 2대까지
        rule.onNodeWithContentDescription("기타 줄이기").performClick()
        rule.runOnIdle { assertEquals(setOf("guitar"), picked) }
    }

    @Test fun bandGuitarTwoNeedsGuitarOne() {
        band()
        rule.onNodeWithText("다음").assertIsNotEnabled()
        rule.onNodeWithText("아직 고른 악기가 없어요").assertExists()
        rule.onNodeWithContentDescription("기타 2, 기타 1을 먼저 골라 주세요").performClick()
        rule.runOnIdle { assertEquals(emptySet<String>(), picked) }

        rule.onNodeWithContentDescription("기타 1").performClick()
        rule.onNodeWithContentDescription("기타 2").performClick()
        rule.runOnIdle { assertEquals(setOf("guitar", Demo.GUITAR2), picked) }
        rule.onNodeWithText("기타 1 · 기타 2").assertExists()
        rule.onNodeWithText(Demo.guitarNote(2)!!).assertExists()

        rule.onNodeWithContentDescription("기타 1, 선택됨").performClick()   // 기타 1을 빼면 기타 2도 빠진다
        rule.runOnIdle { assertEquals(emptySet<String>(), picked) }
    }

    @Test fun bandPicksSeveralInstruments() {
        band()
        rule.onNodeWithContentDescription("드럼").performClick()
        rule.onNodeWithContentDescription("베이스").performClick()
        rule.onNodeWithContentDescription("피아노").performClick()
        rule.runOnIdle { assertEquals(setOf("drums", "bass", "piano"), picked) }
        rule.onNodeWithText("드럼 · 베이스 · 피아노").assertExists()
        rule.onNodeWithContentDescription("피아노, 선택됨").performClick()
        rule.runOnIdle { assertEquals(setOf("drums", "bass"), picked) }
        rule.onNodeWithText("다음").assertIsEnabled().performClick()
        rule.runOnIdle { assertEquals(1, next) }
    }
}
