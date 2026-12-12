package com.team3.rocky

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.OpenableColumns
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.team3.rocky.auth.AuthRepository
import com.team3.rocky.server.LibrarySync
import java.io.File

/*
 * 악기 이름·밴드 구성 규칙.
 * 악기 이름: piano, drums, bass, guitar (+ 기타 2대면 guitar2, 사람 파트로는 vocal)
 * (이름 Demo는 처음에 시연용 데이터에서 시작해서 남은 것. 시연용 곡·파일은 11/11에 모두 뺐다.)
 */
val AUDIO_EXT = listOf("mp3", "wav", "flac", "ogg", "m4a")
val IMG_EXT = listOf("png", "jpg", "jpeg", "webp")

// ---------- 화면 모드 (다크 / 라이트) · 언어 ----------
object AppSettings {
    init { Language.current = { lang } }
    private const val PREF = "rocky_settings"
    private const val KEY_DARK = "dark_mode"
    private const val KEY_LANG = "language"

    var dark by mutableStateOf(true)
        private set

    /** 앱 문구 언어. 기본은 한국어. */
    var lang by mutableStateOf(Lang.KO)
        private set

    fun load(ctx: Context) {
        val p = ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE)
        dark = p.getBoolean(KEY_DARK, true)
        lang = Lang.entries.firstOrNull { it.code == p.getString(KEY_LANG, null) } ?: Lang.KO
    }

    fun setDark(ctx: Context, value: Boolean) {
        dark = value
        ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).edit().putBoolean(KEY_DARK, value).apply()
    }

    fun setLang(ctx: Context, value: Lang) {
        lang = value
        ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).edit().putString(KEY_LANG, value.code).apply()
    }
}

// ---------- 저장한 작업 (보관함) ----------
object WorkStore {
    private const val PREF = "rocky"

    // 보관함은 회원마다 따로 저장한다. 로그인 전에는 쓰지 않는다.
    // 같은 내용이 서버(/me/works)에도 있어서, 다른 폰에서 로그인해도 보관함이 그대로다 ([LibrarySync]).
    private fun key(ctx: Context) = key(AuthRepository.currentUserId(ctx))
    private fun key(userId: Long?) = "works_" + (userId ?: "guest")

    fun load(ctx: Context): List<Work> = load(ctx, AuthRepository.currentUserId(ctx))

    internal fun load(ctx: Context, userId: Long?): List<Work> {
        val raw = ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).getString(key(userId), "") ?: ""
        return raw.split("\n").filter { it.isNotBlank() }.mapNotNull { line ->
            val p = line.split("\t")
            if (p.size < 4) null
            else Work(
                id = p[0].toLongOrNull() ?: 0L,
                title = p[1],
                instruments = p[2].split(",").filter { it.isNotBlank() },
                date = p[3],
                original = p.getOrNull(4).orEmpty().split(",").filter { it.isNotBlank() },
                unrecognized = p.getOrNull(5).orEmpty().split(",").filter { it.isNotBlank() },
                personal = p.getOrNull(6) == "1",
                audio = p.getOrNull(7)?.takeIf { it.isNotBlank() },
                jobId = p.getOrNull(8)?.takeIf { it.isNotBlank() },
            )
        }
    }

    fun add(ctx: Context, w: Work) {
        save(ctx, listOf(w) + load(ctx).filter { it.id != w.id })
        LibrarySync.changed(ctx, w.id)
    }

    fun rename(ctx: Context, id: Long, title: String) {
        save(ctx, load(ctx).map { if (it.id == id) it.copy(title = title) else it })
        LibrarySync.changed(ctx, id)
    }

    fun remove(ctx: Context, id: Long) {
        save(ctx, load(ctx).filter { it.id != id })
        LibrarySync.removed(ctx, id)
    }

    private fun save(ctx: Context, list: List<Work>) = save(ctx, AuthRepository.currentUserId(ctx), list)

    /** 회원 탈퇴 뒤 이 폰에 남은 그 회원의 보관함을 지운다. 서버로 보내지 않는다. */
    internal fun forget(ctx: Context, userId: Long) {
        ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).edit().remove(key(userId)).commit()
    }

    /** 동기화가 서버 목록으로 바꿔 쓸 때. 다시 서버로 보내지 않는다. */
    internal fun save(ctx: Context, userId: Long?, list: List<Work>) {
        val raw = list.joinToString("\n") {
            val title = it.title.replace("\t", " ").replace("\n", " ")
            "${it.id}\t$title\t${it.instruments.joinToString(",")}\t${it.date}\t${it.original.joinToString(",")}" +
                "\t${it.unrecognized.joinToString(",")}\t${if (it.personal) "1" else "0"}\t${it.audio.orEmpty()}" +
                "\t${it.jobId.orEmpty()}"
        }
        ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).edit().putString(key(userId), raw).commit()
    }
}

fun displayName(ctx: Context, uri: Uri): String {
    var name = tr("내 곡", "My song")
    ctx.contentResolver.query(uri, null, null, null, null)?.use { c ->
        val i = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
        if (i >= 0 && c.moveToFirst()) name = c.getString(i) ?: name
    }
    return name.substringBeforeLast('.')
}

/** 파일 이름 그대로 (확장자 포함). 서버가 확장자로 음원 형식을 판단한다. */
fun fileName(ctx: Context, uri: Uri): String {
    var name: String? = null
    ctx.contentResolver.query(uri, null, null, null, null)?.use { c ->
        val i = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
        if (i >= 0 && c.moveToFirst()) name = c.getString(i)
    }
    val n = name ?: uri.lastPathSegment?.substringAfterLast('/') ?: "song"
    if ('.' in n) return n
    // 이름에 확장자가 없으면 MIME 종류로 붙인다.
    val ext = when (ctx.contentResolver.getType(uri)) {
        "audio/mpeg" -> "mp3"; "audio/wav", "audio/x-wav", "audio/wave" -> "wav"
        "audio/flac", "audio/x-flac" -> "flac"; "audio/mp4", "audio/x-m4a", "audio/aac" -> "m4a"
        "audio/ogg" -> "ogg"; else -> "mp3"
    }
    return "$n.$ext"
}

/** 파일 이름에 쓸 수 없는 글자를 지운다. */
fun safeFileName(s: String) = s.replace(Regex("[\\\\/:*?\"<>|\\t\\n]"), " ").trim().take(60).ifEmpty { "ROCKY" }
