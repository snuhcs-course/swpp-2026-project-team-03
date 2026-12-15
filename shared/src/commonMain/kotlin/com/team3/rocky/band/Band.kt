// AI-generated with Claude Code, 2026-10-31
package com.team3.rocky.band

import com.team3.rocky.tr

import com.team3.rocky.Work
import kotlin.random.Random

/** 밴드. 초대 코드를 아는 사람은 누구나 참여할 수 있다. */
data class Band(
    val id: Long,
    val name: String,
    val inviteCode: String,
    val ownerId: Long,
    val createdAt: Long,
)

/** 밴드 멤버. 밴드에 참여할 때 이 밴드에서 연주하는 악기를 여러 개 고를 수 있다. */
data class BandMember(
    val userId: Long,
    val nickname: String,
    /** piano, drums, bass, guitar, vocal 중 하나 이상을 쉼표로 이어 쓴 것 (예: "bass,piano") */
    val instrument: String,
    val isOwner: Boolean,
    /** 서버에 프로필 사진을 올린 시각. 사진이 없으면 null */
    val photoAt: Long? = null,
) {
    val parts: List<String> get() = instrument.split(",").filter { it.isNotBlank() }
}

/** 밴드에 공유된 악보. 공유한 시점의 악보 정보를 복사해 둔다. */
data class SharedScore(
    val id: Long,
    val work: Work,
    val sharedById: Long,
    val sharedByName: String,
    val sharedAt: Long,
    /** 서버의 작업 번호. 다른 폰의 밴드원은 이 번호로 악보 파일을 받는다. 폰 안의 공유(예전 버전)는 null. */
    val jobId: String? = null,
)

/** 밴드 목록 화면에 보여줄 요약. */
data class BandSummary(
    val band: Band,
    val memberCount: Int,
    val scoreCount: Int,
    /** 이 밴드에서 내가 맡은 악기 */
    val myInstrument: String,
)

data class BandDetail(
    val band: Band,
    val members: List<BandMember>,
    val scores: List<SharedScore>,
) {
    fun instrumentOf(userId: Long): String? = members.firstOrNull { it.userId == userId }?.instrument
    fun partsOf(userId: Long): List<String> = members.firstOrNull { it.userId == userId }?.parts.orEmpty()
}

sealed class BandResult {
    data class Success(val band: Band) : BandResult()
    data class Failure(val message: String) : BandResult()
}

/** 밴드 이름·초대 코드 규칙. 화면과 저장소가 같은 규칙을 쓰도록 한곳에 모은다. */
object BandRules {
    const val BAND_NAME_LIMIT = 20
    const val CODE_LENGTH = 6
    /** 한 밴드의 최대 인원 (방장 포함). 서버 accounts.MEMBERS_MAX와 같다. */
    const val MEMBERS_MAX = 8

    fun fullMessage() = tr("이 밴드는 인원이 가득 찼어요 (최대 ${MEMBERS_MAX}명)", "This band is full (up to $MEMBERS_MAX members)")

    // 헷갈리기 쉬운 0/O, 1/I/L은 뺀다.
    const val CODE_CHARS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"

    /** 글자 수. 이모티콘도 한 글자로 센다. */
    fun length(s: String) = s.indices.count { !pairedLow(s, it) }

    private fun pairedLow(s: String, i: Int) =
        i > 0 && s[i].isLowSurrogate() && s[i - 1].isHighSurrogate()

    /** [BAND_NAME_LIMIT]자를 넘으면 자른다. 이모티콘이 반으로 잘리지 않게 글자 단위로 자른다. */
    fun limitName(s: String) = if (length(s) <= BAND_NAME_LIMIT) s else s.substring(0, s.indices.filterNot { pairedLow(s, it) }[BAND_NAME_LIMIT])

    /** 문제가 없으면 null, 있으면 화면에 보여줄 메시지. */
    fun validateName(raw: String): String? {
        val name = raw.trim()
        return when {
            name.isEmpty() -> tr("밴드 이름을 입력해 주세요", "Please enter a band name")
            length(name) > BAND_NAME_LIMIT -> tr("밴드 이름은 ${BAND_NAME_LIMIT}자까지 쓸 수 있어요", "Band names can be up to $BAND_NAME_LIMIT characters")
            else -> null
        }
    }

    /** 공백과 하이픈을 지우고 대문자로 바꾼다. "band-33" → "BAND33" */
    fun normalizeCode(raw: String): String =
        raw.filter { !it.isWhitespace() && it != '-' }.uppercase()

    fun validateCode(raw: String): String? {
        val code = normalizeCode(raw)
        return when {
            code.isEmpty() -> tr("초대 코드를 입력해 주세요", "Please enter an invite code")
            code.length != CODE_LENGTH || code.any { it !in CODE_CHARS } -> tr("초대 코드는 영문·숫자 ${CODE_LENGTH}자리예요", "Invite codes are $CODE_LENGTH letters or numbers")
            else -> null
        }
    }

    fun newCode(random: Random = Random.Default): String =
        (1..CODE_LENGTH).map { CODE_CHARS[random.nextInt(CODE_CHARS.length)] }.joinToString("")
}
