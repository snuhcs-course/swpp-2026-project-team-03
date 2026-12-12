package com.team3.rocky.auth

import com.team3.rocky.Lang
import com.team3.rocky.server.parseObject
import org.junit.Assert.assertEquals
import org.junit.Test

/** GET /me에서 '내 정보' 동기화에 쓰는 칸을 읽는 부분. */
class ProfileSyncJsonTest {
    @Test fun readsSettingsAndPhotoTime() {
        val me = parseObject("""{"id":3,"email":"a@b.c","nickname":"에이","instruments":["guitar"],
            "photo_at":1795900000000,"settings":{"dark":false,"lang":"en"}}""")
        assertEquals(false to Lang.EN, ProfileSync.settingsOf(me))
        assertEquals(1795900000000L, ProfileSync.photoAtOf(me))
    }

    @Test fun missingOrNeverSetValuesAreNull() {
        val never = parseObject("""{"id":3,"photo_at":null,"settings":{"dark":null,"lang":null}}""")
        assertEquals(null to null, ProfileSync.settingsOf(never))
        assertEquals(null, ProfileSync.photoAtOf(never))
        // 예전 서버(칸이 없음)도 null
        val old = parseObject("""{"id":3}""")
        assertEquals(null to null, ProfileSync.settingsOf(old))
        assertEquals(null, ProfileSync.photoAtOf(old))
        // 모르는 언어는 무시
        assertEquals(true to null, ProfileSync.settingsOf(parseObject("""{"settings":{"dark":true,"lang":"fr"}}""")))
    }
}
