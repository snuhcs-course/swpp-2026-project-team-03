package com.team3.rocky

import com.team3.rocky.telemetry.AppEvents
import android.os.Build
import android.widget.Toast
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.team3.rocky.server.BugReport
import com.team3.rocky.server.RockyApi
import com.team3.rocky.server.ServerSettings
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** 문제 신고 글자 수 제한 (서버와 같게). */
internal const val BUG_TEXT_MAX = 2000
internal const val BUG_CONTACT_MAX = 200

/** 신고에 같이 보내는 이 폰 정보. 이름·이메일 같은 계정 정보는 넣지 않는다(서버가 로그인으로 안다). */
internal fun bugReportOf(what: String, steps: String, contact: String, screen: String, jobId: String?) = BugReport(
    what = what.trim().take(BUG_TEXT_MAX),
    steps = steps.trim().take(BUG_TEXT_MAX),
    contact = contact.trim().take(BUG_CONTACT_MAX),
    screen = screen,
    jobId = jobId,
    appVersion = BuildConfig.VERSION_NAME,
    device = "${Build.MANUFACTURER} ${Build.MODEL}".trim(),
    os = "Android ${Build.VERSION.RELEASE}",
)

/**
 * '문제 신고하기' (악보 화면 ⋮ 메뉴, 내 정보). 앱을 쓰다가 생긴 문제를 서버로 보낸다 (베타 I10).
 * 악보 자체에 대한 평가는 마지막 장의 별점·의견으로 받으므로 여기서는 사용 중 문제만 받는다.
 *
 * @param screen 어디서 열었는지 (result, account)
 * @param jobId 악보 화면에서 열었으면 그 곡의 서버 작업 번호
 */
@Composable
fun BugReportDialog(screen: String, jobId: String?, onDismiss: () -> Unit) {
    val ctx = LocalContext.current
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    var what by remember { mutableStateOf("") }
    var steps by remember { mutableStateOf("") }
    var contact by remember { mutableStateOf("") }
    var sending by remember { mutableStateOf(false) }
    AlertDialog(
        onDismissRequest = { if (!sending) onDismiss() },
        title = { Text(tr("문제 신고하기", "Report a problem")) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                Text(
                    tr("앱을 쓰다가 불편하거나 이상했던 점을 알려 주세요.\n악보가 맞는지에 대한 평가는 악보 마지막 장의 별점·의견에 남겨 주세요.",
                        "Tell us what went wrong or felt awkward while using the app.\nFor how good a score is, use the stars and comment on its last page."),
                    fontSize = 13.sp, lineHeight = 19.sp, color = cs.onSurfaceVariant,
                )
                Spacer(Modifier.height(12.dp))
                OutlinedTextField(
                    value = what, onValueChange = { what = it.take(BUG_TEXT_MAX) },
                    label = { Text(tr("어떤 문제였나요? (필수)", "What happened? (required)")) },
                    minLines = 3, modifier = Modifier.fillMaxWidth().testTag("bug_what"),
                )
                Spacer(Modifier.height(8.dp))
                OutlinedTextField(
                    value = steps, onValueChange = { steps = it.take(BUG_TEXT_MAX) },
                    label = { Text(tr("무엇을 하다가 그랬나요? (선택)", "What were you doing? (optional)")) },
                    minLines = 2, modifier = Modifier.fillMaxWidth().testTag("bug_steps"),
                )
                Spacer(Modifier.height(8.dp))
                OutlinedTextField(
                    value = contact, onValueChange = { contact = it.take(BUG_CONTACT_MAX) },
                    label = { Text(tr("답을 받을 연락처 (선택)", "Contact for a reply (optional)")) },
                    singleLine = true, modifier = Modifier.fillMaxWidth().testTag("bug_contact"),
                )
                Spacer(Modifier.height(8.dp))
                Text(tr("앱 버전과 휴대폰 기종·OS 버전이 같이 보내져요.", "Your app version, phone model and OS version are sent too."),
                    fontSize = 12.sp, color = cs.onSurfaceVariant)
            }
        },
        confirmButton = {
            TextButton(
                enabled = what.isNotBlank() && !sending,
                modifier = Modifier.testTag("bug_send"),
                onClick = {
                    sending = true
                    val app = ctx.applicationContext
                    val report = bugReportOf(what, steps, contact, screen, jobId)
                    scope.launch {
                        val ok = withContext(Dispatchers.IO) {
                            ServerSettings.isConfigured(app) && runCatching { RockyApi.from(app).reportBug(report) }.isSuccess
                        }
                        sending = false
                        if (ok) {
                            AppEvents.log("bug_report_sent", jobId)
                            Toast.makeText(ctx, tr("보냈어요. 알려 줘서 고마워요!", "Sent. Thanks for letting us know!"), Toast.LENGTH_SHORT).show()
                            onDismiss()
                        } else {
                            AppEvents.error("bug_report_failed", jobId)
                            Toast.makeText(ctx, tr("보내지 못했어요. 인터넷 연결을 확인하고 다시 보내 주세요.", "Couldn't send. Check your connection and try again."), Toast.LENGTH_LONG).show()
                        }
                    }
                },
            ) { Text(if (sending) tr("보내는 중…", "Sending…") else tr("보내기", "Send")) }
        },
        dismissButton = { TextButton(onClick = onDismiss, enabled = !sending) { Text(tr("취소", "Cancel")) } },
    )
}
