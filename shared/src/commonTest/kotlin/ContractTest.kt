import com.team3.rocky.Demo
import com.team3.rocky.band.BandRules
import com.team3.rocky.server.ApiJson
import kotlin.test.*

class ContractTest {
    @Test fun resultWithMissingAudio() {
        val result = ApiJson.result("""{"id":"abc","full_band":{"pdf":"band.pdf"},"instruments":{},"audio_expires_at":2.5}""")
        assertEquals(2500L, result.audioExpiresAt)
        assertNull(result.fullBand.mp3)
    }

    @Test fun instrumentAndNameLimits() {
        assertEquals(setOf("guitar", "guitar2"), Demo.setGuitarCount(emptySet(), 2))
        assertEquals("🎸".repeat(20), BandRules.limitName("🎸".repeat(21)))
    }
}
