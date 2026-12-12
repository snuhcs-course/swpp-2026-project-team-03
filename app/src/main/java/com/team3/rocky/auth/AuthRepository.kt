// AI-generated with Claude Code, 2026-10-15
package com.team3.rocky.auth

import android.content.Context
import com.team3.rocky.server.Backend
import com.team3.rocky.tr
import com.team3.rocky.server.MemberApiException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import com.team3.rocky.server.parseObject
import java.io.IOException

sealed class AuthResult {
    data class Success(val user: User) : AuthResult()
    /** 칸별 오류. 화면은 해당 입력칸 아래에 메시지를 보여준다. */
    data class Invalid(val errors: Map<SignUpValidator.Field, String>) : AuthResult()
    data class Failure(val message: String) : AuthResult()
    /** 다른 폰에 로그인되어 있다. 화면은 [message]로 경고하고, 확인하면 force로 다시 로그인한다. */
    data class LoggedInElsewhere(val message: String) : AuthResult()
}

/** 인증코드 보내기·확인·비밀번호 다시 정하기의 결과. [field]는 잘못된 칸(email, code, password), 모르면 null. */
sealed class CodeResult {
    object Ok : CodeResult()
    data class Error(val field: String?, val message: String) : CodeResult()
}

/**
 * 회원가입·로그인·로그아웃과 로그인 상태(세션)를 맡는다.
 * 회원 정보는 [accounts]에 둔다 (앱은 ROCKY 서버, 테스트는 폰 안의 DB).
 * 세션은 회원 정보와 서버 토큰을 SharedPreferences에 저장해서 앱을 껐다 켜도, 서버에 닿지 않아도 유지된다.
 */
class AuthRepository(
    context: Context,
    private val accounts: AccountService = Backend.accounts(context),
    private val clock: () -> Long = System::currentTimeMillis,
) {
    private val prefs = context.applicationContext.getSharedPreferences(PREF, Context.MODE_PRIVATE)

    suspend fun signUp(form: SignUpForm): AuthResult = withContext(Dispatchers.IO) {
        val errors = SignUpValidator.validate(form).toMutableMap()
        if (errors.isNotEmpty()) return@withContext AuthResult.Invalid(errors)
        val email = SignUpValidator.normalizeEmail(form.email)
        val nickname = form.nickname.trim()
        try {
            val s = accounts.signUp(email, form.password, nickname, INSTRUMENT_ORDER.filter { it in form.instruments }, clock(),
                form.code.filter { it.isDigit() })
            // 가입하면 바로 로그인된 상태로 시작한다.
            startSession(s)
            AuthResult.Success(s.user)
        } catch (e: UserDatabase.DuplicateException) {
            val field = if (e.column == UserDatabase.C_NICKNAME) SignUpValidator.Field.NICKNAME else SignUpValidator.Field.EMAIL
            val message = if (field == SignUpValidator.Field.NICKNAME) tr("이미 사용 중인 닉네임이에요", "This nickname is taken")
                else tr("이미 가입된 이메일이에요", "This email is already registered")
            AuthResult.Invalid(mapOf(field to message))
        } catch (e: MemberApiException) {
            if (e.field == "code") AuthResult.Invalid(mapOf(SignUpValidator.Field.CODE to (e.message ?: CODE_WRONG)))
            else AuthResult.Failure(e.message ?: OFFLINE)
        } catch (e: IOException) {
            AuthResult.Failure(OFFLINE)
        }
    }

    /** 서버가 이메일 인증·비밀번호 찾기를 쓰는지. 서버에 닿지 않으면 null (화면은 가입할 때 서버 답을 따른다). */
    suspend fun options(): AuthOptions? = withContext(Dispatchers.IO) { runCatching { accounts.options() }.getOrNull() }

    /** [email]로 인증코드를 보낸다. 가입 여부를 숨기기 위해 비밀번호 찾기는 없는 이메일이어도 Ok. */
    suspend fun sendEmailCode(email: String, purpose: CodePurpose): CodeResult = codeCall {
        accounts.sendEmailCode(SignUpValidator.normalizeEmail(email), purpose)
    }

    suspend fun verifyEmailCode(email: String, purpose: CodePurpose, code: String): CodeResult = codeCall {
        accounts.verifyEmailCode(SignUpValidator.normalizeEmail(email), purpose, code.filter { it.isDigit() })
    }

    /** 비밀번호를 다시 정한다. 성공하면 이 계정은 모든 폰에서 로그아웃되고, 새 비밀번호로 로그인한다. */
    suspend fun resetPassword(email: String, code: String, password: String, confirm: String): CodeResult {
        SignUpValidator.passwordError(password)?.let { return CodeResult.Error("password", it) }
        SignUpValidator.passwordConfirmError(password, confirm)?.let { return CodeResult.Error("password_confirm", it) }
        return codeCall {
            accounts.resetPassword(SignUpValidator.normalizeEmail(email), code.filter { it.isDigit() }, password)
        }
    }

    private suspend fun codeCall(block: () -> Unit): CodeResult = withContext(Dispatchers.IO) {
        try {
            block()
            CodeResult.Ok
        } catch (e: MemberApiException) {
            CodeResult.Error(e.field, e.message ?: OFFLINE)
        } catch (e: UnsupportedOperationException) {
            CodeResult.Error(null, tr("지금은 이메일 인증을 쓸 수 없어요", "Email codes aren't available right now"))
        } catch (e: IOException) {
            CodeResult.Error(null, OFFLINE)
        }
    }

    suspend fun login(email: String, password: String, force: Boolean = false): AuthResult = withContext(Dispatchers.IO) {
        val normalized = SignUpValidator.normalizeEmail(email)
        if (normalized.isEmpty() || password.isEmpty()) {
            return@withContext AuthResult.Failure(tr("이메일과 비밀번호를 입력해 주세요", "Enter your email and password"))
        }
        // 없는 이메일인지 틀린 비밀번호인지 알려주지 않는다 (가입 여부를 알아내는 것을 막기 위해).
        val s = try {
            accounts.login(normalized, password, clock(), force)
        } catch (e: LoggedInElsewhereException) {
            return@withContext AuthResult.LoggedInElsewhere(LOGGED_IN_ELSEWHERE)
        } catch (e: MemberApiException) {
            return@withContext AuthResult.Failure(e.message ?: OFFLINE)
        } catch (e: IOException) {
            return@withContext AuthResult.Failure(OFFLINE)
        } ?: return@withContext AuthResult.Failure(WRONG_CREDENTIALS)
        startSession(s)
        AuthResult.Success(s.user)
    }

    /** 회원가입 화면에서 입력하는 동안 바로 알려주기 위한 중복 확인. 서버에 닿지 않으면 false (가입할 때 다시 확인한다). */
    suspend fun isEmailTaken(email: String): Boolean = withContext(Dispatchers.IO) {
        runCatching { accounts.emailTaken(SignUpValidator.normalizeEmail(email)) }.getOrDefault(false)
    }

    suspend fun isNicknameTaken(nickname: String, exceptUserId: Long? = null): Boolean = withContext(Dispatchers.IO) {
        val me = session()?.takeIf { exceptUserId != null && it.user.id == exceptUserId }
        runCatching { accounts.nicknameTaken(nickname.trim(), me) }.getOrDefault(false)
    }

    /** 내 정보 수정. 성공하면 바뀐 회원 정보를, 실패하면 화면에 보여줄 메시지를 돌려준다. */
    suspend fun updateProfile(user: User, nickname: String, instruments: Set<String>): Result<User> =
        withContext(Dispatchers.IO) {
            val n = nickname.trim()
            SignUpValidator.nicknameError(n)?.let { return@withContext Result.failure(IllegalArgumentException(it)) }
            val me = session()?.takeIf { it.user.id == user.id } ?: Session(user, "")
            try {
                val updated = accounts.updateProfile(me, n, INSTRUMENT_ORDER.filter { it in instruments })
                startSession(Session(updated, me.token))
                Result.success(updated)
            } catch (e: UserDatabase.DuplicateException) {
                Result.failure(IllegalArgumentException(tr("이미 사용 중인 닉네임이에요", "This nickname is taken")))
            } catch (e: MemberApiException) {
                Result.failure(IllegalArgumentException(e.message ?: OFFLINE))
            } catch (e: IOException) {
                Result.failure(IllegalArgumentException(OFFLINE))
            }
        }

    /** [beforeRevoke] runs on the background thread before the server revokes the login (e.g. sending app events). */
    fun logout(beforeRevoke: () -> Unit = {}) {
        val s = session()
        prefs.edit().remove(KEY_USER_ID).remove(KEY_TOKEN).remove(KEY_USER).apply()
        if (s != null && s.token.isNotEmpty()) Thread { runCatching(beforeRevoke); accounts.logout(s) }.start()
    }

    /**
     * 회원 탈퇴. 서버에서 지워지면 이 폰에 남은 그 회원의 보관함·동기화 기록·프로필 사진도 지우고 로그아웃한다.
     * 실패하면 화면에 보여줄 메시지를 돌려준다 (비밀번호 틀림, 서버에 닿지 않음).
     */
    suspend fun deleteAccount(context: Context, password: String): Result<Unit> = withContext(Dispatchers.IO) {
        val s = session() ?: return@withContext Result.failure(IllegalStateException(OFFLINE))
        if (password.isEmpty()) return@withContext Result.failure(IllegalArgumentException(WRONG_PASSWORD))
        try {
            accounts.deleteAccount(s, password)
        } catch (e: WrongPasswordException) {
            return@withContext Result.failure(IllegalArgumentException(WRONG_PASSWORD))
        } catch (e: MemberApiException) {
            return@withContext Result.failure(IllegalArgumentException(e.message ?: OFFLINE))
        } catch (e: IOException) {
            return@withContext Result.failure(IllegalArgumentException(OFFLINE))
        }
        val app = context.applicationContext
        com.team3.rocky.WorkStore.forget(app, s.user.id)
        com.team3.rocky.server.LibrarySync.forget(app, s.user.id)
        com.team3.rocky.ProfileStore.forget(app, s.user.id)
        forget()
        Result.success(Unit)
    }

    /** 서버가 이 폰의 로그인을 끝냈을 때 (다른 폰에서 로그인함). 서버에는 보낼 것이 없어 폰에서만 지운다. */
    fun forget() {
        prefs.edit().remove(KEY_USER_ID).remove(KEY_TOKEN).remove(KEY_USER).apply()
    }

    /** 로그인한 회원. 로그인하지 않았으면 null. */
    fun currentUser(): User? = session()?.user

    private fun session(): Session? {
        if (prefs.getLong(KEY_USER_ID, NO_USER) == NO_USER) return null
        val user = prefs.getString(KEY_USER, null)?.let { runCatching { ServerAccounts.user(parseObject(it)) }.getOrNull() }
            ?: return null
        val token = prefs.getString(KEY_TOKEN, "").orEmpty()
        // 서버를 쓰는데 토큰이 없으면 예전(폰 안에만 저장하던) 로그인이다. 다시 로그인하게 한다.
        if (token.isEmpty() && accounts !is LocalAccounts) return null
        return Session(user, token)
    }

    private fun startSession(s: Session) {
        prefs.edit().putLong(KEY_USER_ID, s.user.id).putString(KEY_TOKEN, s.token)
            .putString(KEY_USER, ServerAccounts.toJson(s.user).toString()).apply()
    }

    companion object {
        val WRONG_CREDENTIALS get() = tr("이메일 또는 비밀번호가 맞지 않아요", "Wrong email or password")
        val LOGGED_IN_ELSEWHERE get() = tr(
            "다른 핸드폰에서 로그인중입니다.\n돌리고 있는 곡이 있으면 취소됩니다",
            "This account is logged in on another phone.\nAny song being made there will be cancelled",
        )
        val WRONG_PASSWORD get() = tr("비밀번호가 맞지 않아요", "Wrong password")
        val CODE_WRONG get() = tr("인증코드가 맞지 않아요", "Wrong code")
        val OFFLINE get() = tr(
            "서버에 연결하지 못했어요. 인터넷 연결을 확인해 주세요",
            "Can't reach the server. Check your internet connection",
        )
        private const val PREF = "rocky_session"
        private const val KEY_USER_ID = "user_id"
        private const val KEY_TOKEN = "token"
        private const val KEY_USER = "user"
        private const val NO_USER = -1L
        private val INSTRUMENT_ORDER = listOf("piano", "drums", "bass", "guitar", "vocal")

        /** 보관함처럼 회원별로 나눠 저장하는 데이터가 쓰는 현재 회원 id. 로그인 전이면 null. */
        fun currentUserId(context: Context): Long? =
            context.getSharedPreferences(PREF, Context.MODE_PRIVATE).getLong(KEY_USER_ID, NO_USER)
                .takeIf { it != NO_USER }

        /**
         * 다른 폰에서 바꾼 닉네임·악기를 서버(GET /me)에서 받아 이 폰에 저장된 로그인 정보에 반영한다.
         * 지금 로그인한 회원이 아니거나 바뀐 것이 없으면 아무것도 하지 않고 false.
         */
        fun refreshUser(context: Context, user: User): Boolean {
            val prefs = context.getSharedPreferences(PREF, Context.MODE_PRIVATE)
            if (prefs.getLong(KEY_USER_ID, NO_USER) != user.id) return false
            val json = ServerAccounts.toJson(user).toString()
            if (prefs.getString(KEY_USER, null) == json) return false
            prefs.edit().putString(KEY_USER, json).apply()
            return true
        }

        /** 서버 API에 보낼 로그인 토큰. 로그인 전이면 null. */
        fun token(context: Context): String? =
            context.getSharedPreferences(PREF, Context.MODE_PRIVATE).getString(KEY_TOKEN, null)?.takeIf { it.isNotEmpty() }
    }
}
