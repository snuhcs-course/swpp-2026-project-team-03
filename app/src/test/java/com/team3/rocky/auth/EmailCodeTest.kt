// AI-generated with Claude Code, 2026-11-30
package com.team3.rocky.auth

import com.team3.rocky.server.MemberApi
import com.team3.rocky.server.MemberApiException
import com.team3.rocky.testutil.FakeHttp
import com.team3.rocky.testutil.FakeHttp.Companion.json
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.fail
import org.junit.Test

/** 이메일 인증코드 [ServerAccounts]: 가입할 때 코드 보내기, 코드 요청·확인, 비밀번호 다시 정하기, 예전 서버. */
class EmailCodeTest {
    private val userJson = """{"id":4,"email":"a@b.com","nickname":"가나","instruments":[],"provider":"EMAIL","created_at":100}"""
    private fun accounts(s: FakeHttp) = ServerAccounts { token -> MemberApi(s.url, "", token) }
    private fun body(s: FakeHttp, i: Int = 0) = JSONObject(String(s.requests[i].body, Charsets.UTF_8))

    @Test fun signUpSendsTheCode() {
        FakeHttp(mapOf("POST /auth/signup" to json(201, """{"token":"t","user":$userJson}"""))).use { s ->
            accounts(s).signUp("a@b.com", "12345678a", "가나", emptyList(), 0, "123456")
            assertEquals("123456", body(s).getString("code"))
        }
    }

    @Test fun optionsFromServerAndOldServer() {
        FakeHttp(mapOf("GET /auth/options" to json(200, """{"email_verification":true,"password_reset":true}"""))).use { s ->
            assertEquals(AuthOptions(emailVerification = true, passwordReset = true), accounts(s).options())
        }
        FakeHttp(emptyMap()).use { s ->  // 이 기능이 없는 서버는 404
            assertEquals(AuthOptions.NONE, accounts(s).options())
        }
    }

    @Test fun requestAndVerifyCode() {
        FakeHttp(mapOf(
            "POST /auth/email-code" to json(200, """{"sent":true}"""),
            "POST /auth/email-code/verify" to json(200, """{"ok":true}"""),
        )).use { s ->
            val a = accounts(s)
            a.sendEmailCode("a@b.com", CodePurpose.RESET)
            assertEquals("reset", body(s, 0).getString("purpose"))
            assertEquals("a@b.com", body(s, 0).getString("email"))
            a.verifyEmailCode("a@b.com", CodePurpose.SIGNUP, "654321")
            assertEquals("signup", body(s, 1).getString("purpose"))
            assertEquals("654321", body(s, 1).getString("code"))
        }
    }

    @Test fun wrongCodeKeepsTheField() {
        FakeHttp(mapOf("POST /auth/email-code/verify" to json(422, """{"detail":"인증코드가 맞지 않아요","field":"code"}"""))).use { s ->
            try {
                accounts(s).verifyEmailCode("a@b.com", CodePurpose.SIGNUP, "000000"); fail()
            } catch (e: MemberApiException) {
                assertEquals("code", e.field)
                assertEquals("인증코드가 맞지 않아요", e.message)
            }
        }
    }

    @Test fun resetPasswordSendsCodeAndPassword() {
        FakeHttp(mapOf("POST /auth/password-reset" to json(200, """{"ok":true}"""))).use { s ->
            accounts(s).resetPassword("a@b.com", "123456", "newpass2026")
            val b = body(s)
            assertEquals("123456", b.getString("code"))
            assertEquals("newpass2026", b.getString("password"))
        }
    }

    @Test fun localAccountsHaveNoEmailCodes() {
        val local = object : AccountService {
            override fun signUp(email: String, password: String, nickname: String, instruments: List<String>, now: Long, code: String) = throw AssertionError()
            override fun login(email: String, password: String, now: Long, force: Boolean): Session? = null
            override fun emailTaken(email: String) = false
            override fun nicknameTaken(nickname: String, me: Session?) = false
            override fun updateProfile(me: Session, nickname: String, instruments: List<String>) = throw AssertionError()
            override fun logout(me: Session) = Unit
            override fun deleteAccount(me: Session, password: String) = Unit
        }
        assertEquals(AuthOptions.NONE, local.options())
        try { local.sendEmailCode("a@b.com", CodePurpose.SIGNUP); fail() } catch (_: UnsupportedOperationException) {}
    }
}
