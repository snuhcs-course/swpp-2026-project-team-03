// AI-generated with Claude Code, 2026-11-29
package com.team3.rocky.auth

import com.team3.rocky.server.MemberApi
import com.team3.rocky.server.MemberApiException
import com.team3.rocky.testutil.FakeHttp
import com.team3.rocky.testutil.FakeHttp.Companion.json
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.fail
import org.junit.Test

/** 회원 탈퇴 [ServerAccounts.deleteAccount]: 비밀번호를 보내고, 틀린 비밀번호와 다른 오류를 구분한다. */
class DeleteAccountTest {
    private val me = Session(User(4, "a@b.com", "가나", emptyList(), AuthProvider.EMAIL, 0), "tok")
    private fun accounts(s: FakeHttp) = ServerAccounts { token -> MemberApi(s.url, "", token) }

    @Test fun sendsPasswordWithToken() {
        FakeHttp(mapOf("POST /me/delete" to json(200, """{"deleted":true,"songs_deleted":2,"songs_kept_for_bands":1}"""))).use { s ->
            accounts(s).deleteAccount(me, "12345678a")
            assertEquals("12345678a", JSONObject(String(s.requests[0].body, Charsets.UTF_8)).getString("password"))
        }
    }

    @Test fun wrongPasswordIsItsOwnError() {
        FakeHttp(mapOf("POST /me/delete" to json(401, """{"detail":"비밀번호가 맞지 않아요","field":"password"}"""))).use { s ->
            try { accounts(s).deleteAccount(me, "x"); fail() } catch (_: WrongPasswordException) {}
        }
    }

    @Test fun otherErrorsAreNotWrongPassword() {
        FakeHttp(mapOf("POST /me/delete" to json(500, """{"detail":"down"}"""))).use { s ->
            try { accounts(s).deleteAccount(me, "x"); fail() } catch (e: MemberApiException) { assertEquals(500, e.code) }
        }
    }
}
