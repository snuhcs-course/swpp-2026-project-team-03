// AI-generated with Claude Code, 2026-10-15
package com.team3.rocky.auth

import com.team3.rocky.auth.SignUpValidator.Field
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SignUpValidatorTest {
    private val valid = SignUpForm(
        email = "rocky@snu.ac.kr", password = "band2026", passwordConfirm = "band2026",
        nickname = "락스타", over14 = true, agreeTerms = true, agreePrivacy = true,
    )

    @Test fun validFormHasNoErrors() = assertTrue(SignUpValidator.validate(valid).isEmpty())

    @Test fun instrumentsAreOptional() = assertTrue(SignUpValidator.validate(valid.copy(instruments = emptySet())).isEmpty())

    @Test fun emailIsTrimmedAndLowercased() = assertEquals("rocky@snu.ac.kr", SignUpValidator.normalizeEmail("  Rocky@SNU.ac.kr "))

    @Test fun rejectsMalformedEmails() {
        listOf("", "rocky", "rocky@", "@snu.ac.kr", "rocky@snu", "ro cky@snu.ac.kr").forEach {
            assertNotNull(it, SignUpValidator.emailError(it))
        }
    }

    @Test fun passwordRules() {
        assertNotNull(SignUpValidator.passwordError("abc123"))      // too short
        assertNotNull(SignUpValidator.passwordError("abcdefgh"))    // no digit
        assertNotNull(SignUpValidator.passwordError("12345678"))    // no letter
        assertNotNull(SignUpValidator.passwordError("band 2026"))   // whitespace
        assertNotNull(SignUpValidator.passwordError("a1".repeat(33)))  // 66 chars
        assertNull(SignUpValidator.passwordError("band2026"))
    }

    @Test fun confirmMustMatch() {
        val errors = SignUpValidator.validate(valid.copy(passwordConfirm = "band2027"))
        assertEquals(setOf(Field.PASSWORD_CONFIRM), errors.keys)
    }

    @Test fun nicknameRules() {
        assertNotNull(SignUpValidator.nicknameError("a"))
        assertNotNull(SignUpValidator.nicknameError("가".repeat(13)))
        assertNotNull(SignUpValidator.nicknameError("rock star"))
        assertNotNull(SignUpValidator.nicknameError("rock!"))
        assertNull(SignUpValidator.nicknameError("  Rocky_03 "))
    }

    @Test fun koreanJamoIsAllowedOnlyWhileTyping() {
        // '락스ㅏ'처럼 한글을 치는 도중의 모음 낱자는 입력 중에만 오류로 보지 않는다.
        assertNull(SignUpValidator.nicknameError("락스ㅏ", typing = true))
        assertNotNull(SignUpValidator.nicknameError("락스ㅏ"))
        // 자음(초성)은 12/5부터 닉네임에 그대로 쓸 수 있다.
        assertNull(SignUpValidator.nicknameError("락스ㅌ"))
        assertNull(SignUpValidator.nicknameError("락스타"))
        // 초성만 쓴 닉네임도 된다 (모음 낱자만은 아직 안 됨).
        assertNull(SignUpValidator.nicknameError("ㅊㅇ"))
        assertNull(SignUpValidator.nicknameError("ㄹㅋ_03"))
        assertNotNull(SignUpValidator.nicknameError("ㅏㅏ"))
    }

    @Test fun allRequiredAgreementsAreNeeded() {
        listOf(valid.copy(over14 = false), valid.copy(agreeTerms = false), valid.copy(agreePrivacy = false)).forEach {
            assertEquals(setOf(Field.AGREEMENT), SignUpValidator.validate(it).keys)
        }
    }

    // 이메일 인증코드(CODE)는 서버가 확인하므로 폰 안 검사에는 없다.
    @Test fun emptyFormReportsEveryField() =
        assertEquals(Field.entries.toSet() - Field.CODE, SignUpValidator.validate(SignUpForm()).keys)
}
