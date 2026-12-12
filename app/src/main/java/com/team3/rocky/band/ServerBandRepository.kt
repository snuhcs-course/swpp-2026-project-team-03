package com.team3.rocky.band

import android.content.Context
import com.team3.rocky.Work
import com.team3.rocky.auth.AuthRepository
import com.team3.rocky.auth.User
import com.team3.rocky.server.MemberApi
import com.team3.rocky.server.MemberApiException
import com.team3.rocky.server.ScoreStore
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.*
import com.team3.rocky.server.*
import java.io.IOException

/**
 * ROCKY 서버의 밴드 DB (server/rocky_server/accounts.py). 다른 폰의 회원과 같은 밴드에 들어가고,
 * 공유한 악보는 서버의 작업 번호로 밴드원이 받는다. 로그인 토큰으로 누가 부르는지 서버가 안다.
 */
class ServerBandRepository(
    context: Context,
    private val api: () -> MemberApi = { MemberApi.from(context.applicationContext, AuthRepository.token(context)) },
) : BandRepository {
    private val ctx = context.applicationContext

    override suspend fun myBands(user: User): List<BandSummary> = io(emptyList()) {
        MemberJson.summaries(api().get("/bands"))
    }

    override suspend fun detail(bandId: Long): BandDetail? = io(null) {
        MemberJson.detail(parseObject(api().get("/bands/$bandId")))
    }

    override suspend fun create(user: User, name: String, instrument: String): BandResult {
        BandRules.validateName(name)?.let { return BandResult.Failure(it) }
        return result { api().post("/bands", buildJsonObject { put("name", name.trim()); put("instruments", parts(instrument)) }) }
    }

    override suspend fun join(user: User, code: String, instrument: String): BandResult {
        BandRules.validateCode(code)?.let { return BandResult.Failure(it) }
        return result {
            api().post("/bands/join", buildJsonObject { put("code", BandRules.normalizeCode(code)); put("instruments", parts(instrument)) })
        }
    }

    /** 화면은 고른 악기를 쉼표로 이어 넘긴다. 서버에는 목록으로 보낸다. */
    private fun parts(instrument: String) = instrument.split(",").filter { it.isNotBlank() }.asJson()

    override suspend fun leave(user: User, bandId: Long) = io(Unit) { api().post("/bands/$bandId/leave"); Unit }

    override suspend fun share(user: User, bandId: Long, work: Work): Boolean = io(false) {
        // 밴드원이 다른 폰에서 받을 수 있게 서버 작업 번호를 같이 올린다
        val jobId = ScoreStore.load(ctx, work.id)?.result?.id
        val body = buildJsonObject {
            put("work_id", work.id)
            put("title", work.title)
            put("instruments", work.instruments.asJson())
            put("date", work.date)
            put("original", work.original.asJson())
            put("job_id", jobId ?: work.jobId)
        }
        parseObject(api().post("/bands/$bandId/scores", body)).flag("created")
    }

    override suspend fun rename(user: User, bandId: Long, name: String): BandResult {
        BandRules.validateName(name)?.let { return BandResult.Failure(it) }
        return result { api().patch("/bands/$bandId", buildJsonObject { put("name", name.trim()) }) }
    }

    override suspend fun renameScore(user: User, bandId: Long, scoreId: Long, title: String): Boolean = io(false) {
        if (title.isBlank()) return@io false
        api().patch("/bands/$bandId/scores/$scoreId", buildJsonObject { put("title", title.trim()) })
        true
    }

    override suspend fun renameMyWork(userId: Long, workId: Long, title: String) = io(Unit) {
        api().patch("/me/works/$workId", buildJsonObject { put("title", title.trim()) })
        Unit
    }

    /** 닉네임은 서버의 회원 정보 하나만 바꾸면 밴드에도 보인다. */
    override suspend fun updateNickname(user: User) = Unit

    override suspend fun isShared(userId: Long, workId: Long): Boolean = io(false) {
        parseObject(api().get("/me/works/$workId/shared")).flag("shared")
    }

    private suspend fun <T> io(fallback: T, block: () -> T): T = withContext(Dispatchers.IO) {
        try { block() } catch (e: IOException) { fallback } catch (e: IllegalArgumentException) { fallback }
    }

    private suspend fun result(block: () -> String): BandResult = withContext(Dispatchers.IO) {
        try {
            BandResult.Success(MemberJson.band(parseObject(block())))
        } catch (e: MemberApiException) {
            BandResult.Failure(e.message ?: com.team3.rocky.tr("요청을 처리하지 못했어요", "Couldn't do that"))
        } catch (e: IOException) {
            BandResult.Failure(
                com.team3.rocky.tr("서버에 연결하지 못했어요. 인터넷 연결을 확인해 주세요", "Can't reach the server. Check your internet connection"),
            )
        }
    }
}
