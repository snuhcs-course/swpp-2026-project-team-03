package com.team3.rocky.band

import android.content.Context
import androidx.sqlite.db.SupportSQLiteDatabase
import app.cash.sqldelight.driver.android.AndroidSqliteDriver
import com.team3.rocky.db.BandStore

class BandDatabase(context: Context, name: String? = DB_NAME) : BandStorage(
    AndroidSqliteDriver(BandStore.Schema, context.applicationContext, name,
        callback = object : AndroidSqliteDriver.Callback(BandStore.Schema) {
            override fun onConfigure(db: SupportSQLiteDatabase) {
                db.setForeignKeyConstraintsEnabled(true)
            }
        })
) {
    companion object { const val DB_NAME = "rocky_bands.db" }
}
