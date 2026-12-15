import app.cash.sqldelight.driver.jdbc.sqlite.JdbcSqliteDriver
import com.team3.rocky.Work
import com.team3.rocky.band.BandStorage
import com.team3.rocky.db.BandStore
import kotlin.test.*

class BandStorageTest {
    @Test fun duplicateSharesAndCascade() {
        val driver = JdbcSqliteDriver(JdbcSqliteDriver.IN_MEMORY)
        driver.execute(null, "PRAGMA foreign_keys = ON", 0)
        BandStore.Schema.create(driver)
        val store = BandStorage(driver)
        try {
            val id = store.inTransaction {
                val band = store.insertBand("Rock", "ABC234", 5, 1)
                store.insertMember(band, 5, "Lee", "bass", 1)
                band
            }
            val song = Work(1, "곡", listOf("bass", "piano"), "2026", listOf("bass"))
            assertTrue(store.insertScore(id, song, 5, "Lee", 2))
            assertFalse(store.insertScore(id, song, 5, "Lee", 3))
            assertEquals(song, store.scores(id).single().work)
            assertEquals(1, store.bandsOf(5).single().scoreCount)
            store.updateNickname(5, "Park")
            assertEquals("Park", store.scores(id).single().sharedByName)
            store.deleteBand(id)
            assertFalse(store.isMember(id, 5))
            assertFalse(store.isWorkShared(1))
        } finally {
            store.close()
        }
    }

    @Test fun versionOneUpgradeRetainsScores() {
        val driver = JdbcSqliteDriver(JdbcSqliteDriver.IN_MEMORY)
        try {
            driver.execute(null, "CREATE TABLE shared_scores(title TEXT)", 0)
            driver.execute(null, "INSERT INTO shared_scores VALUES ('Rock')", 0)
            BandStore.Schema.migrate(driver, 1, BandStore.Schema.version)
            driver.executeQuery(null, "SELECT title, original FROM shared_scores", {
                assertTrue(it.next().value)
                assertEquals("Rock", it.getString(0))
                assertEquals("", it.getString(1))
                app.cash.sqldelight.db.QueryResult.Unit
            }, 0)
        } finally {
            driver.close()
        }
    }
}
