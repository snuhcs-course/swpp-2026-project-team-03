package com.team3.rocky

import android.content.Context
import android.provider.OpenableColumns
import com.team3.rocky.progress.AudioFile
import com.team3.rocky.telemetry.AppEvents

// Where the app reports its events (Beta Testing Plan 3.2, I5). The sending is in telemetry/AppEvents.

/**
 * Fixed English name of the screen on top, for screen_view events and crash reports. These names are
 * what the beta analysis groups by, so change them only together with the analysis.
 */
fun screenName(screen: Screen, tab: Tab): String = when (screen) {
    Screen.Login -> "login"
    Screen.SignUp -> "signup"
    Screen.ResetPassword -> "reset_password"
    Screen.Account -> "account"
    Screen.Main -> when (tab) {
        Tab.NEW -> "home"
        Tab.PROGRESS -> "progress"
        Tab.STORAGE -> "library"
        Tab.BANDS -> "bands"
    }
    Screen.Lineup -> "lineup"
    Screen.Upload -> "upload"
    is Screen.Result -> "result"
    Screen.BandJoin -> "band_join"
    is Screen.BandDetail -> "band_detail"
    is Screen.ShareToBand -> "share_to_band"
    is Screen.PickScore -> "pick_score"
}

/** Next on the instrument screen: which instruments (app names, e.g. guitar2 for two guitars). */
fun instrumentsChosen(lineup: Set<String>) {
    AppEvents.log("instruments_chosen", props = mapOf("instruments" to Demo.ordered(lineup)))
}

/** File extension as sent in file_picked / file_rejected (format only, never the name). */
fun audioFormat(fileName: String): String =
    fileName.substringAfterLast('.', "").lowercase().takeIf { it.length in 1..5 && it.all(Char::isLetterOrDigit) } ?: "unknown"

/**
 * Files uploaded during this run of the app, to notice the same song sent again (same_file_uploaded:
 * the user may think a job is stuck). Kept in memory only, and only as name and size together; the
 * name never leaves the phone.
 */
object UploadHistory {
    private val seen = HashSet<String>()

    /** True if a file with the same name and size was already uploaded in this run; remembers this one. */
    @Synchronized fun seenBefore(ctx: Context, audio: AudioFile): Boolean {
        val size = size(ctx, audio) ?: return false
        return !seen.add("${audio.fileName}|$size")
    }

    /** Size in bytes of the chosen file, or null if the phone does not say. */
    fun size(ctx: Context, audio: AudioFile): Long? = runCatching {
        ctx.contentResolver.query(audio.uri, arrayOf(OpenableColumns.SIZE), null, null, null)?.use { c ->
            if (c.moveToFirst() && !c.isNull(0)) c.getLong(0) else null
        }
    }.getOrNull()
}
