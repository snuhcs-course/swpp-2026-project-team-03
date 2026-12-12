package com.team3.rocky.band

import app.cash.sqldelight.db.SqlDriver
import com.team3.rocky.Work
import com.team3.rocky.db.BandStore

open class BandStorage(private val driver: SqlDriver) {
    private val db = BandStore(driver)
    private val q = db.bandsQueries

    init { q.cleanDemo() }

    fun close() = driver.close()
    fun <T> inTransaction(block: () -> T): T = db.transactionWithResult { block() }

    fun insertBand(name: String, code: String, owner: Long, now: Long) = inTransaction {
        q.addBand(name, code, owner, now)
        q.lastId().executeAsOne()
    }

    fun findBand(id: Long) = q.findBand(id, ::Band).executeAsOneOrNull()
    fun findBandByCode(code: String) = q.byCode(code, ::Band).executeAsOneOrNull()
    fun codeExists(code: String) = findBandByCode(code) != null
    fun deleteBand(id: Long) { q.removeBand(id) }
    fun rename(bandId: Long, name: String) { q.renameBand(name, bandId) }
    fun setOwner(bandId: Long, userId: Long) { q.transfer(userId, bandId) }
    fun bandsOf(userId: Long) = q.listBands(userId) { id, name, code, owner, time, part, members, scores ->
        BandSummary(Band(id, name, code, owner, time), members.toInt(), scores.toInt(), part)
    }.executeAsList()

    fun insertMember(bandId: Long, userId: Long, nickname: String, instrument: String, now: Long) {
        q.joinBand(bandId, userId, nickname, instrument, now)
    }

    fun isMember(bandId: Long, userId: Long) = q.membership(bandId, userId).executeAsOneOrNull() != null
    fun updateNickname(userId: Long, nickname: String) {
        db.transaction {
            q.renameMember(nickname, userId)
            q.renameAuthor(nickname, userId)
        }
    }
    fun deleteMember(bandId: Long, userId: Long) { q.leaveBand(bandId, userId) }
    fun members(bandId: Long, ownerId: Long) = q.members(bandId) { id, nickname, part ->
        BandMember(id, nickname, part, id == ownerId)
    }.executeAsList()

    fun insertScore(bandId: Long, work: Work, byId: Long, byName: String, now: Long) = inTransaction {
        q.share(bandId, work.id, work.title, work.instruments.joinToString(","), work.date,
            work.original.joinToString(","), byId, byName, now)
        q.changedRows().executeAsOne() > 0
    }

    fun renameScore(scoreId: Long, title: String) { q.renameScore(title, scoreId) }
    fun isWorkShared(workId: Long) = q.shared(workId).executeAsOneOrNull() != null
    fun renameSharedWork(userId: Long, workId: Long, title: String) { q.renameWork(title, userId, workId) }
    fun scores(bandId: Long) = q.scores(bandId) { id, workId, title, parts, date, original, by, name, time ->
        SharedScore(id, Work(workId, title, parts.csv(), date, original.csv()), by, name, time)
    }.executeAsList()

    private fun String.csv() = split(",").filter(String::isNotBlank)
}
