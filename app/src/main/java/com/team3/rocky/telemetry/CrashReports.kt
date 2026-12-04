package com.team3.rocky.telemetry

import com.google.firebase.crashlytics.FirebaseCrashlytics

/**
 * Firebase Crashlytics (Beta Testing Plan 3.2, I7): crashes, non-fatal errors and ANRs (Android 11+)
 * go to the Firebase console. Every report carries the screen the user was on, as the custom key
 * [SCREEN_KEY], using the same screen names as the screen_view events.
 *
 * Without app/google-services.json (CI, or a member without the file) Firebase is not set up and
 * every call here does nothing.
 */
object CrashReports {
    const val SCREEN_KEY = "screen"

    private val crashlytics: FirebaseCrashlytics? by lazy { runCatching { FirebaseCrashlytics.getInstance() }.getOrNull() }

    /** Called once from MainActivity: follows screen changes from then on. */
    fun start() {
        val c = crashlytics ?: return
        runCatching { c.setCustomKey(SCREEN_KEY, AppEvents.screen) }
        AppEvents.screenListener = { name -> runCatching { c.setCustomKey(SCREEN_KEY, name) } }
    }

    /**
     * Collection is off in the manifest and turned on only once the terms are accepted (terms §6 and the
     * privacy notice name Google / Firebase Crashlytics). [justAgreed]: the user agreed just now, so a
     * crash recorded before (e.g. on the terms screen) is deleted instead of being sent.
     */
    fun consent(agreed: Boolean, justAgreed: Boolean = false) {
        val c = crashlytics ?: return
        runCatching {
            if (justAgreed) c.deleteUnsentReports()
            c.setCrashlyticsCollectionEnabled(agreed)
        }
    }

    /** Whether reports can be sent from this build (google-services.json was present). */
    val enabled: Boolean get() = crashlytics != null

    /** Debug builds only (My info): proves a crash reaches the console with the screen name. */
    fun testCrash(): Nothing = throw RuntimeException("ROCKY test crash from a debug build (beta plan I7)")
}
