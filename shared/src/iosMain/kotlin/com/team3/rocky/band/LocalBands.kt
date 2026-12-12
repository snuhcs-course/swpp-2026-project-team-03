package com.team3.rocky.band

import app.cash.sqldelight.driver.native.NativeSqliteDriver
import com.team3.rocky.db.BandStore

/** Local-only mode, matching Android's Backend.local. Live memberships always come from /bands. */
object LocalBands {
    fun open() = openDatabase("rocky_bands.db")

    internal fun openDatabase(name: String): BandStorage {
        val driver = NativeSqliteDriver(BandStore.Schema, name)
        driver.execute(null, "PRAGMA foreign_keys = ON", 0)
        return BandStorage(driver)
    }
}
