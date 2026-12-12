package com.team3.rocky

import android.content.Context
import android.widget.Toast

internal fun showMessage(context: Context, message: String, long: Boolean = false) {
    Toast.makeText(context.applicationContext, message, if (long) Toast.LENGTH_LONG else Toast.LENGTH_SHORT).show()
}
