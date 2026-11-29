package com.team3.rocky.auth

import android.content.Context
import com.team3.rocky.AppSettings
import com.team3.rocky.Lang
import com.team3.rocky.ProfileStore
import com.team3.rocky.server.Backend
import com.team3.rocky.server.MemberApi
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import org.json.JSONObject

/**
 * '내 정보'를 계정에 붙여서 어느 폰에서 로그인해도 같게 한다 (보관함은 [com.team3.rocky.server.LibrarySync]).
 * 닉네임·악기·프로필 사진·다크 모드·언어를 GET /me로 받아 이 폰에 맞추고, 이 폰에서 바꾼 다크 모드·언어는 PUT /me/settings로 올린다.
 */
object ProfileSync {
    /** 서버에서 받은 것 중 이 폰과 달랐던 것. 화면에 반영하는 것은 부른 쪽(메인 스레드)이 한다. */
    data class Pulled(val user: User?, val photoChanged: Boolean, val dark: Boolean?, val lang: Lang?)

    /** GET /me의 settings. 어느 폰에서도 정한 적 없으면 null. */
    internal fun settingsOf(me: JSONObject): Pair<Boolean?, Lang?> {
        val s = me.optJSONObject("settings") ?: return null to null
        val dark = if (s.has("dark") && !s.isNull("dark")) s.getBoolean("dark") else null
        val lang = if (s.has("lang") && !s.isNull("lang")) Lang.entries.firstOrNull { it.code == s.getString("lang") } else null
        return dark to lang
    }

    internal fun photoAtOf(me: JSONObject): Long? =
        if (me.has("photo_at") && !me.isNull("photo_at")) me.getLong("photo_at") else null

    /**
     * 서버의 '내 정보'를 받아 이 폰에 저장한다. IO 스레드에서 부른다. 서버에 닿지 않으면 예외.
     * 서버에 다크 모드·언어가 아직 없으면(처음 쓰는 계정) 이 폰의 값을 올린다.
     */
    fun pull(ctx: Context): Pulled? {
        if (Backend.local) return null
        val app = ctx.applicationContext
        val token = AuthRepository.token(app) ?: return null
        val userId = AuthRepository.currentUserId(app) ?: return null
        val me = JSONObject(MemberApi.from(app, token).get("/me"))
        val user = ServerAccounts.user(me).takeIf { it.id == userId } ?: return null
        val userChanged = AuthRepository.refreshUser(app, user)
        val photoChanged = runCatching { ProfileStore.syncOwn(app, token, userId, photoAtOf(me)) }.getOrDefault(false)
        var (dark, lang) = settingsOf(me)
        // 처음 쓰는 계정이거나, 이 폰에서 바꾼 설정을 아직 못 올렸으면 서버 값으로 되돌리지 않고 이 폰 값을 올린다.
        if ((dark == null && lang == null) || unsent(app)) {
            runCatching { push(app, token) }
            dark = null; lang = null
        }
        return Pulled(
            user = if (userChanged) user else null,
            photoChanged = photoChanged,
            dark = dark?.takeIf { it != AppSettings.dark },
            lang = lang?.takeIf { it != AppSettings.lang },
        )
    }

    private val io = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    /** '내 정보'에서 다크 모드·언어를 바꿔 저장했을 때 서버에도 올린다. 실패하면 다음 [pull] 때 다시 올린다. */
    fun pushSettings(ctx: Context) {
        if (Backend.local) return
        val app = ctx.applicationContext
        val token = AuthRepository.token(app) ?: return
        setUnsent(app, true)
        io.launch { runCatching { push(app, token) } }
    }

    private fun push(ctx: Context, token: String) {
        MemberApi.from(ctx, token).call("PUT", "/me/settings",
            JSONObject().put("dark", AppSettings.dark).put("lang", AppSettings.lang.code))
        setUnsent(ctx, false)
    }

    // 이 폰에서 바꾼 다크 모드·언어를 아직 서버에 못 올렸는지 (인터넷이 끊겼을 때 등). 다음 pull 때 다시 올린다.
    private fun prefs(ctx: Context) = ctx.getSharedPreferences("rocky_profile_sync", Context.MODE_PRIVATE)
    private fun unsent(ctx: Context) = prefs(ctx).getBoolean("settings_unsent", false)
    private fun setUnsent(ctx: Context, value: Boolean) = prefs(ctx).edit().putBoolean("settings_unsent", value).commit()
}
