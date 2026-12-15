package com.team3.rocky.score

import java.io.File

fun MeasureClock.Companion.fromFile(file: File?): MeasureClock? =
    file?.takeIf { it.isFile }?.let { runCatching { parse(it.readBytes()) }.getOrNull() }
