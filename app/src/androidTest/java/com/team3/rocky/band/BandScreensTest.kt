// AI-generated with Claude Code, 2026-12-11
package com.team3.rocky.band

import android.content.Context
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextClearance
import androidx.compose.ui.test.performTextInput
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.team3.rocky.AppSettings
import com.team3.rocky.Lang
import com.team3.rocky.RockyTheme
import com.team3.rocky.Work
import com.team3.rocky.auth.AuthProvider
import com.team3.rocky.auth.User
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * 밴드 화면 (US-12, US-13): 목록, 만들기·참여하기, 상세(초대 코드·멤버·공유 악보·나가기), 결과에서 밴드에 공유.
 * 서버 대신 폰 안의 저장소(LocalBandRepository, 메모리 DB)로 화면만 본다.
 */
@RunWith(AndroidJUnit4::class)
class BandScreensTest {
    @get:Rule val rule = createComposeRule()
    private val ctx = ApplicationProvider.getApplicationContext<Context>()
    private lateinit var db: BandDatabase
    private lateinit var local: LocalBandRepository
    private lateinit var repo: BandRepository
    private var now = 1_000L
    private val savedLang = AppSettings.lang

    private val me = User(1, "u1@snu.ac.kr", "락스타", listOf("bass"), AuthProvider.EMAIL, 0)
    private val friend = User(2, "u2@snu.ac.kr", "드러머", listOf("drums"), AuthProvider.EMAIL, 0)
    private val work = Work(id = 77, title = "Immigrant Song", instruments = listOf("drums", "bass", "guitar"), date = "2026.12.11 12:00")

    @Before fun setUp() {
        AppSettings.setLang(ctx, Lang.KO)
        db = BandDatabase(ctx, name = null)
        local = LocalBandRepository(ctx, db) { now++ }
        repo = SameThread(local)
    }

    /**
     * 공유·나가기 뒤의 Toast는 화면 코루틴이 이어지는 스레드에서 뜬다. 앱에서는 메인 스레드지만, Compose 테스트의
     * 코루틴은 저장소가 IO 스레드로 갔다 오면 그 IO 스레드에서 이어져서 Toast가 죽는다. 그래서 테스트에서는 이 둘만
     * 부른 스레드(클릭한 메인 스레드)에서 끝나게 한다. 메모리 DB라 잠깐 막아도 된다.
     */
    private class SameThread(private val r: LocalBandRepository) : BandRepository by r {
        override suspend fun share(user: User, bandId: Long, work: Work): Boolean = runBlocking { r.share(user, bandId, work) }
        override suspend fun leave(user: User, bandId: Long) = runBlocking { r.leave(user, bandId) }
    }

    @After fun tearDown() {
        db.close()
        AppSettings.setLang(ctx, savedLang)   // 다른 테스트가 보는 언어를 바꿔 두지 않는다
    }

    private fun newBand(name: String = "우리 밴드") =
        runBlocking { (repo.create(me, name, "bass") as BandResult.Success).band }

    private fun waitForText(text: String) =
        rule.waitUntil(5_000) { rule.onAllNodes(hasText(text, substring = true)).fetchSemanticsNodes().isNotEmpty() }

    @Test fun listShowsEmptyState() {
        var added = 0
        rule.setContent { RockyTheme { BandListScreen(me, repo, onBack = null, onOpen = {}, onAdd = { added++ }) } }
        waitForText("참여한 밴드가 없어요.")
        rule.onNodeWithTag("band_add").performClick()
        rule.runOnIdle { assertEquals(1, added) }
    }

    @Test fun listOpensABand() {
        val band = newBand()
        var opened = -1L
        rule.setContent { RockyTheme { BandListScreen(me, repo, onBack = null, onOpen = { opened = it }, onAdd = {}) } }
        waitForText("멤버 1명 · 공유 악보 0개")
        rule.onNodeWithTag("band_${band.id}").performClick()
        rule.runOnIdle { assertEquals(band.id, opened) }
    }

    @Test fun createNeedsAnInstrumentThenCreates() {
        var done = -1L
        rule.setContent { RockyTheme { BandJoinScreen(me, repo, onBack = {}, onDone = { done = it }) } }
        rule.onNodeWithTag("band_name").performTextInput("새 밴드")
        rule.onNodeWithTag("band_submit").performClick()
        rule.onNodeWithTag("band_error").assertExists()
        rule.onNodeWithTag("part_bass").performClick()
        rule.onNodeWithTag("part_guitar").performClick()
        rule.onNodeWithTag("band_submit").performClick()
        rule.waitUntil(5_000) { done > 0 }
        val mine = runBlocking { repo.myBands(me) }.single()
        assertEquals("새 밴드", mine.band.name)
        assertEquals(done, mine.band.id)
        assertEquals(listOf("bass", "guitar"), runBlocking { repo.detail(done) }!!.partsOf(me.id).sorted())
    }

    @Test fun joinWithAWrongCodeThenTheRightOne() {
        val band = newBand()
        var done = -1L
        rule.setContent { RockyTheme { BandJoinScreen(friend, repo, onBack = {}, onDone = { done = it }) } }
        rule.onNodeWithTag("mode_join").performClick()
        rule.onNodeWithTag("part_drums").performClick()
        rule.onNodeWithTag("band_code").performTextInput("ZZZZZZ")
        rule.onNodeWithTag("band_submit").performClick()
        rule.waitUntil(5_000) { rule.onAllNodes(hasTestTag("band_error")).fetchSemanticsNodes().isNotEmpty() }
        assertEquals(-1L, done)

        rule.onNodeWithTag("band_code").performTextClearance()
        rule.onNodeWithTag("band_code").performTextInput(band.inviteCode.lowercase())
        rule.onNodeWithTag("band_submit").performClick()
        rule.waitUntil(5_000) { done == band.id }
        assertEquals(2, runBlocking { repo.detail(band.id) }!!.members.size)
    }

    @Test fun detailShowsCodeMembersAndScoresAndLeaves() {
        val band = newBand()
        runBlocking {
            repo.join(friend, band.inviteCode, "drums")
            assertTrue(repo.share(me, band.id, work))
        }
        var left = 0
        var opened: String? = "none"
        rule.setContent {
            RockyTheme {
                BandDetailScreen(me, repo, band.id, onBack = {}, onOpenScore = { _, part -> opened = part },
                    onShareScore = {}, onNewScore = {}, onLeft = { left++ })
            }
        }
        waitForText("Immigrant Song")
        rule.onNodeWithTag("band_invite_code").assertExists()
        rule.onNodeWithText(band.inviteCode).assertExists()
        rule.onNodeWithText("락스타").assertExists()
        rule.onNodeWithText("드러머").assertExists()
        rule.onNodeWithText("방장").assertExists()
        rule.onNodeWithTag("band_rename").assertExists()          // 방장만 밴드 이름을 바꿀 수 있다

        val score = runBlocking { repo.detail(band.id) }!!.scores.single()
        rule.onNodeWithTag("band_score_${score.id}").performScrollTo().performClick()
        rule.runOnIdle { assertEquals("bass", opened) }           // 이 밴드에서 내 악기가 먼저 골라진다

        rule.onNodeWithTag("band_leave").performScrollTo().performClick()
        rule.onNodeWithText("밴드에서 나갈까요?").assertExists()
        rule.onNodeWithTag("band_leave_confirm").performClick()
        rule.waitUntil(5_000) { left == 1 }
        assertTrue(runBlocking { repo.myBands(me) }.isEmpty())
    }

    @Test fun memberWhoIsNotTheLeaderCannotRenameTheBand() {
        val band = newBand()
        runBlocking { repo.join(friend, band.inviteCode, "drums") }
        rule.setContent {
            RockyTheme {
                BandDetailScreen(friend, repo, band.id, onBack = {}, onOpenScore = { _, _ -> }, onShareScore = {},
                    onNewScore = {}, onLeft = {})
            }
        }
        waitForText("공유된 악보가 없어요.")
        rule.onNodeWithTag("band_rename").assertDoesNotExist()
    }

    @Test fun shareFromAResultToABand() {
        val band = newBand()
        var shared = 0
        rule.setContent {
            RockyTheme { ShareToBandScreen(me, repo, listOf(work), onBack = {}, onShared = { shared++ }, onAddBand = {}) }
        }
        rule.waitUntil(5_000) { rule.onAllNodes(hasTestTag("share_to_${band.id}")).fetchSemanticsNodes().isNotEmpty() }
        rule.onNodeWithTag("share_to_${band.id}").performClick()
        rule.waitUntil(5_000) { shared == 1 }
        assertEquals(listOf("Immigrant Song"), runBlocking { repo.detail(band.id) }!!.scores.map { it.work.title })
    }

    @Test fun shareWithoutABandOffersToMakeOne() {
        var add = 0
        rule.setContent {
            RockyTheme { ShareToBandScreen(me, repo, listOf(work), onBack = {}, onShared = {}, onAddBand = { add++ }) }
        }
        waitForText("아직 참여한 밴드가 없어요.")
        rule.onNodeWithText("밴드 만들기 · 참여하기").performClick()
        rule.runOnIdle { assertEquals(1, add) }
    }
}
