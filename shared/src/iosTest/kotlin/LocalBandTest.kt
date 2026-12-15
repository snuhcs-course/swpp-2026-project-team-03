import com.team3.rocky.band.LocalBands
import kotlin.test.*

class LocalBandTest {
    @Test fun localBandPersistsAndCascades() {
        val db = LocalBands.openDatabase("rocky_test_bands.db")
        val code = "TEST34"
        db.findBandByCode(code)?.let { db.deleteBand(it.id) }
        val id = try {
            val id = db.insertBand("Simulator", code, 5, 1)
            db.insertMember(id, 5, "Park", "bass", 1)
            id
        } finally {
            db.close()
        }
        val reopened = LocalBands.openDatabase("rocky_test_bands.db")
        try {
            assertEquals("Simulator", reopened.findBand(id)?.name)
            assertTrue(reopened.isMember(id, 5))
            reopened.deleteBand(id)
            assertFalse(reopened.isMember(id, 5))
        } finally {
            reopened.close()
        }
    }
}
