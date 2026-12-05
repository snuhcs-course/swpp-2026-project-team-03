// AI-generated with Claude Code, 2026-10-15 (2026-11-03 수정: 실시간 입력 확인, 이메일 인증, 프로필 사진, 내 정보 수정)
package com.team3.rocky.auth

import com.team3.rocky.telemetry.AppEvents
import android.net.Uri
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusDirection
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.team3.rocky.ButtonShape
import com.team3.rocky.card
import com.team3.rocky.AppSettings
import com.team3.rocky.Avatar
import com.team3.rocky.Demo
import com.team3.rocky.InstrumentIcon
import com.team3.rocky.Lang
import com.team3.rocky.Page
import com.team3.rocky.ProfileStore
import com.team3.rocky.tr
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import com.team3.rocky.Button
import com.team3.rocky.OutlinedButton
import com.team3.rocky.inset
import com.team3.rocky.raisedPrimary
import com.team3.rocky.raised
import com.team3.rocky.success

// ---------- 로그인 ----------
@Composable
fun LoginScreen(auth: AuthRepository, onLoggedIn: (User) -> Unit, onSignUp: () -> Unit, onForgotPassword: () -> Unit = {}) {
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    val focus = LocalFocusManager.current
    var email by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var error by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    // 다른 폰에 로그인되어 있을 때의 경고. 확인하면 그 폰을 로그아웃시키고 이 폰으로 로그인한다.
    var elsewhere by remember { mutableStateOf<String?>(null) }

    fun submit(force: Boolean = false) {
        if (busy) return
        focus.clearFocus()
        busy = true
        error = null
        scope.launch {
            when (val r = auth.login(email, password, force)) {
                is AuthResult.Success -> onLoggedIn(r.user)
                is AuthResult.Failure -> { AppEvents.error("login_failed"); error = r.message }
                is AuthResult.Invalid -> { AppEvents.error("login_invalid"); error = r.errors.values.first() }
                is AuthResult.LoggedInElsewhere -> elsewhere = r.message
            }
            busy = false
        }
    }

    Column(
        Modifier.fillMaxSize().statusBarsPadding().navigationBarsPadding().imePadding().verticalScroll(rememberScrollState()).padding(24.dp),
    ) {
        // 로그인 전에도 언어를 바꿀 수 있게 오른쪽 위에 둔다.
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) { LanguageSwitch() }
        Spacer(Modifier.height(24.dp))
        Text("ROCKY", fontSize = 48.sp, fontWeight = FontWeight.Black, color = cs.primary)
        Text(tr("어떤 곡이든, 우리 밴드 악보로", "Any song, scored for your band"), fontSize = 16.sp, color = cs.onSurfaceVariant)
        Spacer(Modifier.height(40.dp))

        AuthField(
            value = email, onValueChange = { email = it; error = null }, label = tr("이메일", "Email"),
            keyboardType = KeyboardType.Email, tag = "login_email",
            onNext = { focus.moveFocus(FocusDirection.Down) },
        )
        Spacer(Modifier.height(12.dp))
        PasswordField(
            value = password, onValueChange = { password = it; error = null }, label = tr("비밀번호", "Password"),
            imeAction = ImeAction.Done, tag = "login_password", onDone = { submit() },
        )
        if (error != null) {
            Spacer(Modifier.height(10.dp))
            Text(error!!, color = cs.error, fontSize = 13.sp, modifier = Modifier.testTag("login_error"))
        }
        Spacer(Modifier.height(24.dp))
        Button(shape = ButtonShape,
            onClick = { submit() }, enabled = !busy,
            modifier = Modifier.fillMaxWidth().height(56.dp).testTag("login_submit"),
        ) {
            if (busy) CircularProgressIndicator(Modifier.size(22.dp), strokeWidth = 2.dp, color = cs.onPrimary)
            else Text(tr("로그인", "Log in"), fontSize = 17.sp)
        }
        TextButton(onClick = onForgotPassword, enabled = !busy,
            modifier = Modifier.align(Alignment.End).testTag("login_forgot")) {
            Text(tr("비밀번호를 잊으셨나요?", "Forgot your password?"), fontSize = 13.sp)
        }
        Spacer(Modifier.height(4.dp))
        OutlinedButton(shape = ButtonShape,
            onClick = onSignUp, enabled = !busy,
            modifier = Modifier.fillMaxWidth().height(52.dp).testTag("go_signup"),
        ) { Text(tr("이메일로 회원가입", "Sign up with email")) }
    }
    elsewhere?.let { message ->
        AlertDialog(
            onDismissRequest = { elsewhere = null },
            text = { Text(message) },
            confirmButton = {
                TextButton(onClick = { elsewhere = null; submit(force = true) }, modifier = Modifier.testTag("login_force")) {
                    Text(tr("이 기기에서 로그인", "Log in here"))
                }
            },
            dismissButton = { TextButton(onClick = { elsewhere = null }) { Text(tr("취소", "Cancel")) } },
        )
    }
}

// ---------- 회원가입 ----------
@Composable
fun SignUpScreen(auth: AuthRepository, onBack: () -> Unit, onSignedUp: (User) -> Unit) {
    val ctx = LocalContext.current
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    val focus = LocalFocusManager.current
    var form by remember { mutableStateOf(SignUpForm()) }
    // 가입하기를 누른 뒤에는 비어 있는 칸도 오류를 보여준다.
    var submitted by remember { mutableStateOf(false) }
    var serverErrors by remember { mutableStateOf<Map<SignUpValidator.Field, String>>(emptyMap()) }
    var failure by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var termsDialog by remember { mutableStateOf<Pair<String, String>?>(null) }

    // 이미 가입된 이메일·닉네임은 입력을 멈추면 바로 알려준다.
    var emailTaken by remember { mutableStateOf(false) }
    var nicknameTaken by remember { mutableStateOf(false) }
    LaunchedEffect(form.email) {
        emailTaken = false
        if (SignUpValidator.emailError(form.email) == null) { delay(300); emailTaken = auth.isEmailTaken(form.email) }
    }
    LaunchedEffect(form.nickname) {
        nicknameTaken = false
        if (SignUpValidator.nicknameError(form.nickname) == null) { delay(300); nicknameTaken = auth.isNicknameTaken(form.nickname) }
    }

    // 이메일 인증: 서버가 받을 때만 (메일 설정이 없는 서버는 예전처럼 바로 가입).
    var options by remember { mutableStateOf<AuthOptions?>(null) }
    LaunchedEffect(Unit) { options = auth.options() }
    var serverNeedsCode by remember { mutableStateOf(false) }  // 처음에 서버에 닿지 않았는데 가입할 때 코드를 요구한 경우
    val needCode = options?.emailVerification == true || serverNeedsCode
    var codeSentTo by remember { mutableStateOf<String?>(null) }   // 인증코드를 보낸 이메일
    var codeVerified by remember { mutableStateOf(false) }
    var codeMsg by remember { mutableStateOf<String?>(null) }
    var sending by remember { mutableStateOf(false) }
    var checking by remember { mutableStateOf(false) }
    var resendIn by remember { mutableStateOf(0) }
    LaunchedEffect(resendIn) { if (resendIn > 0) { delay(1000); resendIn -= 1 } }
    val typedEmail = SignUpValidator.normalizeEmail(form.email)
    // 인증한 뒤 이메일을 바꾸면 다시 인증한다.
    LaunchedEffect(typedEmail) {
        if (codeSentTo != null && codeSentTo != typedEmail) {
            codeSentTo = null; codeVerified = false; codeMsg = null; resendIn = 0
            form = form.copy(code = "")
        }
    }

    fun verifyCode() {
        if (checking || codeSentTo == null || codeVerified) return
        checking = true
        scope.launch {
            when (val r = auth.verifyEmailCode(typedEmail, CodePurpose.SIGNUP, form.code)) {
                CodeResult.Ok -> { codeVerified = true; codeMsg = null; focus.moveFocus(FocusDirection.Down) }
                is CodeResult.Error -> codeMsg = r.message
            }
            checking = false
        }
    }
    // 6자리를 다 넣으면 바로 확인한다.
    LaunchedEffect(form.code) { if (form.code.length == 6 && codeSentTo != null && !codeVerified) verifyCode() }

    // 프로필 사진 (선택)
    var photoUri by remember { mutableStateOf<Uri?>(null) }
    var photo by remember { mutableStateOf<ImageBitmap?>(null) }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri != null) { photoUri = uri; photo = ProfileStore.preview(ctx, uri) }
    }

    fun show(value: String) = submitted || value.isNotEmpty()
    val emailErr = serverErrors[SignUpValidator.Field.EMAIL]
        ?: SignUpValidator.emailError(form.email)?.takeIf { show(form.email) }
        ?: tr("이미 가입된 이메일이에요", "This email is already registered").takeIf { emailTaken }
        ?: codeMsg.takeIf { codeSentTo == null }
    val codeErr = serverErrors[SignUpValidator.Field.CODE] ?: codeMsg.takeIf { codeSentTo != null }
    val passwordErr = SignUpValidator.passwordError(form.password)?.takeIf { show(form.password) }
    val confirmErr = SignUpValidator.passwordConfirmError(form.password, form.passwordConfirm)
        ?.takeIf { show(form.passwordConfirm) }
    val nicknameErr = serverErrors[SignUpValidator.Field.NICKNAME]
        ?: SignUpValidator.nicknameError(form.nickname, typing = !submitted)?.takeIf { show(form.nickname) }
        ?: tr("이미 사용 중인 닉네임이에요", "This nickname is taken").takeIf { nicknameTaken }
    val agreementErr = SignUpValidator.agreementError(form).takeIf { submitted }

    fun edit(change: (SignUpForm) -> SignUpForm) {
        form = change(form)
        serverErrors = emptyMap()
        failure = null
    }

    fun sendCode() {
        if (sending || resendIn > 0) return
        if (SignUpValidator.emailError(form.email) != null || emailTaken) { submitted = true; return }
        sending = true
        codeMsg = null
        scope.launch {
            when (val r = auth.sendEmailCode(typedEmail, CodePurpose.SIGNUP)) {
                CodeResult.Ok -> {
                    codeSentTo = typedEmail; codeVerified = false; resendIn = 60
                    form = form.copy(code = "")
                    serverErrors = serverErrors - SignUpValidator.Field.CODE
                }
                is CodeResult.Error ->
                    if (r.field == "email") serverErrors = mapOf(SignUpValidator.Field.EMAIL to r.message) else codeMsg = r.message
            }
            sending = false
        }
    }

    fun submit() {
        if (busy) return
        focus.clearFocus()
        submitted = true
        val local = SignUpValidator.validate(form)
        if (local.isNotEmpty() || emailTaken || nicknameTaken) return
        if (needCode && !codeVerified) {
            codeMsg = if (codeSentTo == null) tr("이메일 인증코드를 받아 주세요", "Get an email code first")
                else tr("받은 인증코드를 입력해 주세요", "Enter the code we emailed you")
            return
        }
        busy = true
        scope.launch {
            when (val r = auth.signUp(form)) {
                is AuthResult.Success -> {
                    photoUri?.let { ProfileStore.save(ctx, r.user.id, it) }
                    onSignedUp(r.user)
                }
                is AuthResult.Invalid -> {
                    serverErrors = r.errors
                    if (SignUpValidator.Field.CODE in r.errors) {
                        serverNeedsCode = true
                        codeVerified = false
                        // 코드를 받기 전이면 이메일 칸에 안내하고, 받은 뒤면 코드 칸에 보여 준다.
                        if (codeSentTo == null) { codeMsg = r.errors[SignUpValidator.Field.CODE]; serverErrors = serverErrors - SignUpValidator.Field.CODE }
                    }
                }
                is AuthResult.Failure -> { AppEvents.error("signup_failed"); failure = r.message }
                is AuthResult.LoggedInElsewhere -> failure = r.message  // 가입은 새 계정이라 오지 않는다
            }
            busy = false
        }
    }

    Page(tr("회원가입", "Sign up"), onBack, dividers = true, bottom = {
        Button(shape = ButtonShape,
            onClick = { submit() }, enabled = !busy,
            modifier = Modifier.fillMaxWidth().height(56.dp).testTag("signup_submit"),
        ) {
            if (busy) CircularProgressIndicator(Modifier.size(22.dp), strokeWidth = 2.dp, color = cs.onPrimary)
            else Text(tr("가입하기", "Sign up"), fontSize = 17.sp)
        }
    }) {
        Column(Modifier.fillMaxWidth().weight(1f).imePadding().verticalScroll(rememberScrollState())) {
            Spacer(Modifier.height(16.dp))
            Text(tr("ROCKY와 함께 밴드 악보를 만들어요", "Make band scores with ROCKY"), fontSize = 26.sp, fontWeight = FontWeight.Bold, lineHeight = 34.sp)
            Spacer(Modifier.height(24.dp))

            SectionLabel(tr("계정", "Account"))
            AuthField(
                value = form.email,
                onValueChange = { v -> edit { it.copy(email = v) } },
                label = tr("이메일", "Email"), keyboardType = KeyboardType.Email, tag = "signup_email",
                error = emailErr,
                hint = when {
                    needCode && codeVerified -> tr("✓ 이메일 인증을 마쳤어요", "✓ Email verified")
                    needCode && form.email.isNotEmpty() -> tr("가입하려면 이 이메일로 받은 인증코드가 필요해요", "You'll need a code sent to this email")
                    form.email.isNotEmpty() -> tr("✓ 사용할 수 있는 이메일이에요", "✓ This email works")
                    else -> tr("로그인할 때 아이디로 써요", "You'll use this to log in")
                },
                trailing = if (!needCode || codeVerified) null else ({
                    TextButton(
                        onClick = { sendCode() },
                        enabled = !sending && resendIn == 0 && SignUpValidator.emailError(form.email) == null && !emailTaken,
                        modifier = Modifier.testTag("signup_send_code"),
                    ) {
                        Text(
                            when {
                                sending -> tr("보내는 중", "Sending")
                                resendIn > 0 -> tr("${resendIn}초", "${resendIn}s")
                                codeSentTo != null -> tr("다시 받기", "Resend")
                                else -> tr("인증코드 받기", "Get code")
                            },
                            fontSize = 13.sp,
                        )
                    }
                }),
                onNext = { if (needCode && !codeVerified) sendCode() else focus.moveFocus(FocusDirection.Down) },
            )
            if (needCode && codeSentTo != null && !codeVerified) {
                Spacer(Modifier.height(8.dp))
                AuthField(
                    value = form.code,
                    onValueChange = { v -> edit { it.copy(code = v.filter { c -> c.isDigit() }.take(6)) }; codeMsg = null },
                    label = tr("인증코드 6자리", "6-digit code"), keyboardType = KeyboardType.NumberPassword, tag = "signup_code",
                    error = codeErr,
                    hint = tr("${codeSentTo}로 보냈어요. 10분 안에 입력해 주세요 (메일이 없으면 스팸함도 확인해 주세요)",
                        "Sent to $codeSentTo. Enter it within 10 minutes (check spam if you can't find it)"),
                    trailing = {
                        TextButton(onClick = { verifyCode() }, enabled = form.code.length == 6 && !checking,
                            modifier = Modifier.testTag("signup_verify_code")) { Text(tr("확인", "Verify"), fontSize = 13.sp) }
                    },
                    imeAction = ImeAction.Done, onDone = { verifyCode() },
                )
            }
            Spacer(Modifier.height(8.dp))
            PasswordField(
                value = form.password, onValueChange = { v -> edit { it.copy(password = v) } },
                label = tr("비밀번호", "Password"), tag = "signup_password", error = passwordErr,
                hint = if (form.password.isNotEmpty()) tr("✓ 사용할 수 있는 비밀번호예요", "✓ Good password")
                else tr("영문과 숫자를 포함해 ${SignUpValidator.PASSWORD_MIN}자 이상", "${SignUpValidator.PASSWORD_MIN}+ characters with letters and numbers"),
                onNext = { focus.moveFocus(FocusDirection.Down) },
            )
            Spacer(Modifier.height(8.dp))
            PasswordField(
                value = form.passwordConfirm,
                onValueChange = { v -> edit { it.copy(passwordConfirm = v) } },
                label = tr("비밀번호 확인", "Confirm password"), tag = "signup_password_confirm", error = confirmErr,
                hint = if (form.passwordConfirm.isNotEmpty()) tr("✓ 비밀번호가 일치해요", "✓ Passwords match") else null,
                onNext = { focus.moveFocus(FocusDirection.Down) },
            )

            Spacer(Modifier.height(20.dp))
            SectionLabel(tr("프로필", "Profile"))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Avatar(photo, form.nickname, 64.dp, Modifier.clickable {
                    com.team3.rocky.telemetry.AppEvents.pickerOpened(); picker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
                })
                Spacer(Modifier.width(14.dp))
                Column {
                    Text(tr("프로필 사진 (선택)", "Profile photo (optional)"), fontWeight = FontWeight.Bold)
                    Row {
                        TextButton(onClick = {
                            com.team3.rocky.telemetry.AppEvents.pickerOpened(); picker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
                        }) { Text(if (photo == null) tr("사진 고르기", "Choose photo") else tr("다른 사진", "Change photo")) }
                        if (photo != null) TextButton(onClick = { photo = null; photoUri = null }) {
                            Text(tr("빼기", "Remove"), color = cs.onSurfaceVariant)
                        }
                    }
                }
            }
            Spacer(Modifier.height(8.dp))
            AuthField(
                value = form.nickname, onValueChange = { v -> edit { it.copy(nickname = v) } },
                label = tr("닉네임", "Nickname"), tag = "signup_nickname", error = nicknameErr,
                hint = if (form.nickname.isNotEmpty()) tr("✓ 사용할 수 있는 닉네임이에요", "✓ This nickname works")
                else tr("${SignUpValidator.NICKNAME_MIN}~${SignUpValidator.NICKNAME_MAX}자, 한글·영문·숫자·_", "${SignUpValidator.NICKNAME_MIN}–${SignUpValidator.NICKNAME_MAX} characters: letters, numbers, _"),
                imeAction = ImeAction.Done, onDone = { focus.clearFocus() },
            )
            // 연주하는 악기는 회원가입에서 묻지 않고 밴드에 들어갈 때 고른다 (UAT 의견).
            Spacer(Modifier.height(24.dp))
            SectionLabel(tr("약관 동의", "Agreements"))
            val all = form.over14 && form.agreeTerms && form.agreePrivacy
            AgreementRow(tr("전체 동의", "Agree to all"), all, bold = true, tag = "agree_all") { v ->
                edit { it.copy(over14 = v, agreeTerms = v, agreePrivacy = v) }
            }
            HorizontalDivider(Modifier.padding(vertical = 4.dp), color = cs.surfaceVariant)
            AgreementRow(tr("(필수) 만 14세 이상이에요", "(Required) I'm 14 or older"), form.over14, tag = "agree_age") { v ->
                edit { it.copy(over14 = v) }
            }
            AgreementRow(tr("(필수) 서비스 이용약관", "(Required) Terms of service"), form.agreeTerms, tag = "agree_terms", onView = { termsDialog = terms() }) { v ->
                edit { it.copy(agreeTerms = v) }
            }
            AgreementRow(tr("(필수) 개인정보 수집·이용", "(Required) Privacy policy"), form.agreePrivacy, tag = "agree_privacy", onView = { termsDialog = privacy() }) { v ->
                edit { it.copy(agreePrivacy = v) }
            }
            (agreementErr ?: failure)?.let {
                Spacer(Modifier.height(6.dp))
                Text(it, color = cs.error, fontSize = 13.sp, modifier = Modifier.testTag("signup_error"))
            }
            Spacer(Modifier.height(16.dp))
        }
    }

    termsDialog?.let { (title, body) ->
        AlertDialog(
            onDismissRequest = { termsDialog = null },
            confirmButton = { TextButton(onClick = { termsDialog = null }) { Text(tr("닫기", "Close")) } },
            title = { Text(title) },
            text = { Text(body, fontSize = 14.sp, modifier = Modifier.verticalScroll(rememberScrollState())) },
        )
    }
}

// ---------- 비밀번호 찾기 ----------
/**
 * 가입한 이메일로 인증코드를 받아 비밀번호를 다시 정한다. 바꾸면 이 계정은 모든 폰에서 로그아웃된다.
 * 가입 여부를 알려주지 않으려고, 없는 이메일이어도 "보냈어요"로 넘어간다 (메일은 가지 않음).
 */
@Composable
fun PasswordResetScreen(auth: AuthRepository, onBack: () -> Unit, onDone: () -> Unit) {
    val ctx = LocalContext.current
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    val focus = LocalFocusManager.current
    var options by remember { mutableStateOf<AuthOptions?>(null) }
    LaunchedEffect(Unit) { options = auth.options() }
    var email by remember { mutableStateOf("") }
    var sentTo by remember { mutableStateOf<String?>(null) }
    var code by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var confirm by remember { mutableStateOf("") }
    var errors by remember { mutableStateOf<Map<String, String>>(emptyMap()) }
    var message by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var resendIn by remember { mutableStateOf(0) }
    LaunchedEffect(resendIn) { if (resendIn > 0) { delay(1000); resendIn -= 1 } }
    val unavailable = options?.passwordReset == false

    fun send() {
        if (busy || resendIn > 0) return
        SignUpValidator.emailError(email)?.let { errors = mapOf("email" to it); return }
        focus.clearFocus()
        busy = true
        errors = emptyMap(); message = null
        scope.launch {
            when (val r = auth.sendEmailCode(email, CodePurpose.RESET)) {
                CodeResult.Ok -> { sentTo = SignUpValidator.normalizeEmail(email); resendIn = 60; code = "" }
                is CodeResult.Error -> if (r.field == "email") errors = mapOf("email" to r.message) else message = r.message
            }
            busy = false
        }
    }

    fun change() {
        if (busy) return
        focus.clearFocus()
        busy = true
        errors = emptyMap(); message = null
        scope.launch {
            when (val r = auth.resetPassword(sentTo ?: email, code, password, confirm)) {
                CodeResult.Ok -> {
                    Toast.makeText(ctx, tr("비밀번호를 바꿨어요. 새 비밀번호로 로그인해 주세요", "Password changed. Log in with the new one"),
                        Toast.LENGTH_LONG).show()
                    onDone()
                }
                is CodeResult.Error -> if (r.field != null) errors = mapOf(r.field to r.message) else message = r.message
            }
            busy = false
        }
    }

    Page(tr("비밀번호 찾기", "Reset password"), onBack, dividers = true, bottom = {
        Button(shape = ButtonShape,
            onClick = { if (sentTo == null) send() else change() }, enabled = !busy && !unavailable,
            modifier = Modifier.fillMaxWidth().height(56.dp).testTag("reset_submit"),
        ) {
            if (busy) CircularProgressIndicator(Modifier.size(22.dp), strokeWidth = 2.dp, color = cs.onPrimary)
            else Text(if (sentTo == null) tr("인증코드 받기", "Get code") else tr("비밀번호 바꾸기", "Change password"), fontSize = 17.sp)
        }
    }) {
        Column(Modifier.fillMaxWidth().weight(1f).imePadding().verticalScroll(rememberScrollState())) {
            Spacer(Modifier.height(16.dp))
            Text(tr("가입한 이메일로 인증코드를 보내 드려요", "We'll email a code to your account"),
                fontSize = 22.sp, fontWeight = FontWeight.Bold, lineHeight = 30.sp)
            Spacer(Modifier.height(8.dp))
            Text(tr("비밀번호를 바꾸면 다른 폰에서도 로그아웃돼요", "Changing it logs you out on every phone"),
                fontSize = 13.sp, color = cs.onSurfaceVariant)
            Spacer(Modifier.height(20.dp))
            if (unavailable) {
                Text(tr("지금은 비밀번호 찾기를 쓸 수 없어요", "Password reset isn't available right now"),
                    color = cs.error, fontSize = 13.sp, modifier = Modifier.testTag("reset_unavailable"))
                Spacer(Modifier.height(12.dp))
            }
            AuthField(
                value = email,
                onValueChange = { v ->
                    email = v; errors = errors - "email"; message = null
                    if (sentTo != null && SignUpValidator.normalizeEmail(v) != sentTo) { sentTo = null; resendIn = 0 }
                },
                label = tr("이메일", "Email"), keyboardType = KeyboardType.Email, tag = "reset_email",
                error = errors["email"],
                trailing = if (sentTo == null) null else ({
                    TextButton(onClick = { send() }, enabled = !busy && resendIn == 0, modifier = Modifier.testTag("reset_resend")) {
                        Text(if (resendIn > 0) tr("${resendIn}초", "${resendIn}s") else tr("다시 받기", "Resend"), fontSize = 13.sp)
                    }
                }),
                imeAction = if (sentTo == null) ImeAction.Done else ImeAction.Next,
                onDone = { send() }, onNext = { focus.moveFocus(FocusDirection.Down) },
            )
            if (sentTo != null) {
                Spacer(Modifier.height(8.dp))
                AuthField(
                    value = code, onValueChange = { v -> code = v.filter { it.isDigit() }.take(6); errors = errors - "code" },
                    label = tr("인증코드 6자리", "6-digit code"), keyboardType = KeyboardType.NumberPassword, tag = "reset_code",
                    error = errors["code"],
                    hint = tr("가입한 이메일이면 ${sentTo}로 인증코드가 가요. 10분 안에 입력해 주세요 (스팸함도 확인)",
                        "If $sentTo has an account, a code is on its way. Enter it within 10 minutes (check spam)"),
                    onNext = { focus.moveFocus(FocusDirection.Down) },
                )
                Spacer(Modifier.height(8.dp))
                PasswordField(
                    value = password, onValueChange = { password = it; errors = errors - "password" },
                    label = tr("새 비밀번호", "New password"), tag = "reset_password", error = errors["password"],
                    hint = if (password.isNotEmpty() && SignUpValidator.passwordError(password) == null) tr("✓ 사용할 수 있는 비밀번호예요", "✓ Good password")
                    else tr("영문과 숫자를 포함해 ${SignUpValidator.PASSWORD_MIN}자 이상", "${SignUpValidator.PASSWORD_MIN}+ characters with letters and numbers"),
                    onNext = { focus.moveFocus(FocusDirection.Down) },
                )
                Spacer(Modifier.height(8.dp))
                PasswordField(
                    value = confirm, onValueChange = { confirm = it; errors = errors - "password_confirm" },
                    label = tr("새 비밀번호 확인", "Confirm new password"), tag = "reset_password_confirm",
                    error = errors["password_confirm"],
                    hint = if (confirm.isNotEmpty() && confirm == password) tr("✓ 비밀번호가 일치해요", "✓ Passwords match") else null,
                    imeAction = ImeAction.Done, onDone = { change() },
                )
            }
            message?.let {
                Spacer(Modifier.height(6.dp))
                Text(it, color = cs.error, fontSize = 13.sp, modifier = Modifier.testTag("reset_error"))
            }
            Spacer(Modifier.height(16.dp))
        }
    }
}

// ---------- 내 정보 (수정 · 화면 모드 · 로그아웃) ----------
@Composable
fun AccountScreen(
    user: User,
    auth: AuthRepository,
    photoVersion: Int,
    onBack: () -> Unit,
    onUpdated: (User) -> Unit,
    onLogout: () -> Unit,
    onDeleted: () -> Unit = onLogout,
) {
    val ctx = LocalContext.current
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    val focus = LocalFocusManager.current
    var confirm by remember { mutableStateOf(false) }
    var reporting by remember { mutableStateOf(false) }
    var deleting by remember { mutableStateOf(false) }
    if (deleting) DeleteAccountDialog(auth, onDismiss = { deleting = false }, onDeleted = { deleting = false; onDeleted() })
    if (reporting) com.team3.rocky.BugReportDialog(screen = "account", jobId = null, onDismiss = { reporting = false })
    var nickname by remember(user) { mutableStateOf(user.nickname) }
    var parts by remember(user) { mutableStateOf(user.instruments.toSet()) }
    var error by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    val saved = remember(photoVersion, user.id) { ProfileStore.load(ctx, user.id) }
    // 사진도 닉네임처럼 아래 '수정' 버튼을 눌러야 저장된다. 그 전에는 미리 보기만 한다.
    var newPhoto by remember(user) { mutableStateOf<android.net.Uri?>(null) }
    var newPreview by remember(user) { mutableStateOf<androidx.compose.ui.graphics.ImageBitmap?>(null) }
    var removePhoto by remember(user) { mutableStateOf(false) }
    val photo = when { newPreview != null -> newPreview; removePhoto -> null; else -> saved }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri != null) {
            val preview = ProfileStore.preview(ctx, uri)
            if (preview != null) { newPhoto = uri; newPreview = preview; removePhoto = false }
            else Toast.makeText(ctx, tr("사진을 불러오지 못했어요", "Couldn't load the photo"), Toast.LENGTH_SHORT).show()
        }
    }
    // 화면 모드와 언어도 닉네임·사진처럼 바꾸면 '수정' 버튼이 켜지고, 눌러야 적용된다 (2차 UAT).
    // 다른 폰에서 바꾼 값이 들어오면(ProfileSync) 그 값에서 다시 시작한다.
    var dark by remember(AppSettings.dark) { mutableStateOf(AppSettings.dark) }
    var lang by remember(AppSettings.lang) { mutableStateOf(AppSettings.lang) }
    val settingsDirty = dark != AppSettings.dark || lang != AppSettings.lang
    val profileDirty = nickname.trim() != user.nickname || parts != user.instruments.toSet()
    val dirty = profileDirty || newPhoto != null || removePhoto || settingsDirty
    val nicknameErr = error ?: SignUpValidator.nicknameError(nickname, typing = true)

    fun save() {
        if (busy) return
        focus.clearFocus()
        busy = true
        scope.launch {
            val photoOk = when {
                newPhoto != null -> ProfileStore.save(ctx, user.id, newPhoto!!)
                removePhoto -> { ProfileStore.remove(ctx, user.id); true }
                else -> true
            }
            if (!photoOk) {
                Toast.makeText(ctx, tr("사진을 불러오지 못했어요", "Couldn't load the photo"), Toast.LENGTH_SHORT).show()
                busy = false
                return@launch
            }
            val result = if (profileDirty) auth.updateProfile(user, nickname, parts) else Result.success(user)
            result
                .onSuccess {
                    newPhoto = null; newPreview = null; removePhoto = false
                    val settingsChanged = dark != AppSettings.dark || lang != AppSettings.lang
                    if (dark != AppSettings.dark) AppSettings.setDark(ctx, dark)
                    if (lang != AppSettings.lang) AppSettings.setLang(ctx, lang)
                    // 다른 폰에서 로그인해도 같은 화면 모드·언어가 되게 서버에도 저장한다.
                    if (settingsChanged) ProfileSync.pushSettings(ctx)
                    onUpdated(it); Toast.makeText(ctx, tr("내 정보를 수정했어요", "Profile updated"), Toast.LENGTH_SHORT).show()
                }
                .onFailure { error = it.message }
            busy = false
        }
    }

    Page(tr("내 정보", "Profile"), onBack, bottom = {
        Button(shape = ButtonShape,
            onClick = { save() }, enabled = dirty && nicknameErr == null && !busy,
            modifier = Modifier.fillMaxWidth().height(52.dp).testTag("account_save"),
        ) { Text(if (dirty) tr("수정", "Update") else tr("바뀐 내용이 없어요", "No changes")) }
    }) {
        Column(Modifier.weight(1f).imePadding().verticalScroll(rememberScrollState())) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Avatar(photo, nickname, 72.dp, Modifier.clickable {
                    com.team3.rocky.telemetry.AppEvents.pickerOpened(); picker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
                })
                Spacer(Modifier.width(16.dp))
                Column(Modifier.weight(1f)) {
                    Text(user.nickname, fontSize = 24.sp, fontWeight = FontWeight.Bold)
                    Text(user.email, color = cs.onSurfaceVariant, fontSize = 14.sp)
                    Row {
                        TextButton(onClick = {
                            com.team3.rocky.telemetry.AppEvents.pickerOpened(); picker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
                        }) { Text(tr("사진 바꾸기", "Change photo"), fontSize = 13.sp) }
                        if (photo != null) TextButton(onClick = { newPhoto = null; newPreview = null; removePhoto = true }) {
                            Text(tr("사진 삭제", "Remove photo"), fontSize = 13.sp, color = cs.onSurfaceVariant)
                        }
                    }
                }
            }

            Spacer(Modifier.height(20.dp))
            SectionLabel(tr("프로필 수정", "Edit profile"))
            AuthField(
                value = nickname, onValueChange = { nickname = it; error = null },
                label = tr("닉네임", "Nickname"), tag = "account_nickname", error = nicknameErr,
                hint = tr("${SignUpValidator.NICKNAME_MIN}~${SignUpValidator.NICKNAME_MAX}자, 한글·영문·숫자·_", "${SignUpValidator.NICKNAME_MIN}–${SignUpValidator.NICKNAME_MAX} characters: letters, numbers, _"),
                imeAction = ImeAction.Done, onDone = { focus.clearFocus() },
            )
            Spacer(Modifier.height(12.dp))
            Text(tr("연주하는 악기 (여러 개 가능)", "Instruments you play (pick any)"), fontWeight = FontWeight.Bold)
            Spacer(Modifier.height(10.dp))
            PartChips(parts) { p -> parts = if (p in parts) parts - p else parts + p; error = null }

            Spacer(Modifier.height(24.dp))
            SectionLabel(tr("화면", "Display"))
            Row(
                Modifier.fillMaxWidth().card(RoundedCornerShape(14.dp), cs)
                    .clickable { dark = !dark }
                    .padding(horizontal = 16.dp, vertical = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(Modifier.weight(1f)) {
                    Text(tr("다크 모드", "Dark mode"), fontWeight = FontWeight.Bold)
                    Text(if (dark) tr("어두운 화면", "Dark look") else tr("밝은 화면", "Light look"),
                        fontSize = 12.sp, color = cs.onSurfaceVariant)
                }
                Switch(checked = dark, onCheckedChange = { dark = it },
                    modifier = Modifier.testTag("dark_mode"))
            }

            Spacer(Modifier.height(24.dp))
            SectionLabel(tr("언어", "Language"))
            LanguageSwitch(Modifier.fillMaxWidth(), fill = true, selected = lang, onSelect = { lang = it })
            if (settingsDirty) {
                Spacer(Modifier.height(6.dp))
                Text(tr("아래 '수정'을 누르면 적용돼요", "Tap 'Update' below to apply"), fontSize = 12.sp, color = cs.primary)
            }

            Spacer(Modifier.height(24.dp))
            SectionLabel(tr("계정", "Account"))
            InfoRow(tr("로그인 방법", "Sign-in method"), when (user.provider) {
                AuthProvider.EMAIL -> tr("이메일", "Email"); AuthProvider.GOOGLE -> "Google"; AuthProvider.APPLE -> "Apple"
            })
            InfoRow(tr("가입일", "Joined"), SimpleDateFormat("yyyy.MM.dd", Locale.KOREA).format(Date(user.createdAt)))
            Spacer(Modifier.height(8.dp))
            // 악보 화면이 아닌 곳(업로드·밴드 등)에서 생긴 문제도 여기서 신고한다 (베타 I10).
            TextButton(onClick = { reporting = true }, modifier = Modifier.testTag("report_problem")) {
                Text(tr("문제 신고하기", "Report a problem"))
            }
            // Debug builds only: a crash on purpose, to check Crashlytics with the screen name (beta plan I7).
            if (com.team3.rocky.BuildConfig.DEBUG) {
                TextButton(onClick = { com.team3.rocky.telemetry.CrashReports.testCrash() }, modifier = Modifier.testTag("test_crash")) {
                    val on = com.team3.rocky.telemetry.CrashReports.enabled
                    Text(
                        tr("테스트 크래시 보내기 (디버그, 크래시 보고 ${if (on) "켜짐" else "꺼짐: google-services.json 없음"})",
                            "Send a test crash (debug, crash reports ${if (on) "on" else "off: no google-services.json"})"),
                        color = cs.onSurfaceVariant, fontSize = 13.sp,
                    )
                }
            }
            TextButton(onClick = { confirm = true }, modifier = Modifier.testTag("logout")) {
                Text(tr("로그아웃", "Log out"), color = cs.error)
            }
            TextButton(onClick = { deleting = true }, modifier = Modifier.testTag("delete_account")) {
                Text(tr("회원 탈퇴", "Delete account"), color = cs.onSurfaceVariant, fontSize = 13.sp)
            }
            Spacer(Modifier.height(16.dp))
        }
    }
    if (confirm) {
        AlertDialog(
            onDismissRequest = { confirm = false },
            confirmButton = {
                TextButton(onClick = { confirm = false; onLogout() }, modifier = Modifier.testTag("logout_confirm")) {
                    Text(tr("로그아웃", "Log out"))
                }
            },
            dismissButton = { TextButton(onClick = { confirm = false }) { Text(tr("취소", "Cancel")) } },
            title = { Text(tr("로그아웃할까요?", "Log out?")) },
            text = {
                // 만드는 중인 악보가 있으면 사라진다는 것을 눈에 띄게 알린다 (UAT 의견).
                val running = com.team3.rocky.progress.ScoreJobs.runningCount
                Column {
                    if (running > 0) {
                        Text(
                            tr("지금 만들고 있는 악보 ${running}개가 멈추고 사라져요.\n다 만든 뒤에 로그아웃하는 걸 추천해요.",
                                "$running score(s) in progress will stop and be lost.\nWe suggest logging out after they finish."),
                            color = cs.error, fontWeight = FontWeight.Bold, lineHeight = 21.sp,
                        )
                        Spacer(Modifier.height(8.dp))
                    }
                    Text(tr("완성된 악보는 보관함에 남아요.", "Finished scores stay in your library."))
                }
            },
        )
    }
}

// ---------- 회원 탈퇴 ----------
/**
 * 무엇이 지워지고 무엇이 남는지 알리고, 비밀번호를 한 번 더 받아 탈퇴한다.
 * 지워짐: 계정, 보관함 곡, 프로필 사진, 만들고 있는 곡. 남음: 밴드에 공유한 악보(밴드장 이름으로).
 * 별점·코멘트와 문제 신고는 이름 없이 남는다 (서버 POST /me/delete).
 */
@Composable
fun DeleteAccountDialog(auth: AuthRepository, onDismiss: () -> Unit, onDeleted: () -> Unit) {
    val ctx = LocalContext.current
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    var password by remember { mutableStateOf("") }
    var error by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    AlertDialog(
        onDismissRequest = { if (!busy) onDismiss() },
        title = { Text(tr("회원 탈퇴할까요?", "Delete your account?")) },
        text = {
            Column {
                Text(
                    tr("탈퇴하면 되돌릴 수 없어요.", "This can't be undone."),
                    color = cs.error, fontWeight = FontWeight.Bold,
                )
                Spacer(Modifier.height(8.dp))
                Text(
                    tr(
                        "• 계정, 보관함의 곡, 프로필 사진이 지워져요\n" +
                            "• 만들고 있는 곡은 취소돼요\n" +
                            "• 밴드에 공유한 악보는 밴드에 남아요\n" +
                            "• 남긴 별점·코멘트와 문제 신고는 이름 없이 남아요",
                        "• Your account, library songs and profile photo are deleted\n" +
                            "• Songs being made are cancelled\n" +
                            "• Scores shared with a band stay in the band\n" +
                            "• Your ratings, comments and problem reports stay without your name",
                    ),
                    fontSize = 14.sp, lineHeight = 21.sp,
                )
                Spacer(Modifier.height(12.dp))
                OutlinedTextField(
                    value = password,
                    onValueChange = { password = it; error = null },
                    label = { Text(tr("비밀번호 확인", "Confirm password")) },
                    singleLine = true,
                    enabled = !busy,
                    isError = error != null,
                    supportingText = error?.let { { Text(it) } },
                    visualTransformation = PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                    modifier = Modifier.fillMaxWidth().testTag("delete_password"),
                )
            }
        },
        confirmButton = {
            TextButton(
                enabled = !busy && password.isNotEmpty(),
                onClick = {
                    busy = true
                    scope.launch {
                        val r = auth.deleteAccount(ctx, password)
                        busy = false
                        r.onSuccess { onDeleted() }.onFailure { error = it.message ?: AuthRepository.OFFLINE }
                    }
                },
                modifier = Modifier.testTag("delete_confirm"),
            ) { Text(tr("탈퇴하기", "Delete"), color = cs.error) }
        },
        dismissButton = { TextButton(enabled = !busy, onClick = onDismiss) { Text(tr("취소", "Cancel")) } },
    )
}

// ---------- 언어 고르기 (한국어 / English) ----------
/**
 * 한국어 / English. 로그인 화면에서는 누르는 즉시 바뀌고,
 * 내 정보에서는 [selected]·[onSelect]로 고른 값만 들고 있다가 '수정'을 눌러야 적용된다.
 */
@Composable
fun LanguageSwitch(
    modifier: Modifier = Modifier,
    fill: Boolean = false,
    selected: Lang = AppSettings.lang,
    onSelect: ((Lang) -> Unit)? = null,
) {
    val ctx = LocalContext.current
    val cs = MaterialTheme.colorScheme
    // 소프트 엠보스: 눌린 홈 안에서 고른 언어만 주황으로 떠오른다.
    Row(modifier.inset(RoundedCornerShape(14.dp), cs).padding(4.dp)) {
        Lang.entries.forEach { l ->
            val on = selected == l
            Box(
                (if (fill) Modifier.weight(1f) else Modifier)
                    .then(if (on) Modifier.raisedPrimary(RoundedCornerShape(10.dp), cs) else Modifier.clip(RoundedCornerShape(10.dp)))
                    .clickable { if (onSelect != null) onSelect(l) else AppSettings.setLang(ctx, l) }
                    .padding(horizontal = 14.dp, vertical = 8.dp)
                    .testTag("lang_${l.code}"),
                contentAlignment = Alignment.Center,
            ) {
                Text(l.label, fontSize = 13.sp, fontWeight = if (on) FontWeight.Bold else FontWeight.Normal,
                    color = if (on) cs.onPrimary else cs.onSurface)
            }
        }
    }
}

// ---------- 공통 입력 요소 ----------
@Composable
private fun SectionLabel(text: String) {
    Text(text, fontSize = 13.sp, fontWeight = FontWeight.Bold, color = MaterialTheme.colorScheme.primary)
    Spacer(Modifier.height(8.dp))
}

@Composable
private fun AuthField(
    value: String,
    onValueChange: (String) -> Unit,
    label: String,
    tag: String,
    keyboardType: KeyboardType = KeyboardType.Text,
    error: String? = null,
    hint: String? = null,
    imeAction: ImeAction = ImeAction.Next,
    trailing: (@Composable () -> Unit)? = null,
    onNext: () -> Unit = {},
    onDone: () -> Unit = {},
) {
    val cs = MaterialTheme.colorScheme
    OutlinedTextField(
        value = value, onValueChange = onValueChange, label = { Text(label) },
        singleLine = true, isError = error != null,
        // 틀리면 빨간 글씨(isError), 맞으면(✓ 로 시작하는 안내) 초록 글씨 (12/5 챈).
        supportingText = (error ?: hint)?.let { msg -> { Text(msg, color = if (error == null && msg.startsWith("✓")) cs.success else Color.Unspecified) } },
        trailingIcon = trailing,
        keyboardOptions = KeyboardOptions(keyboardType = keyboardType, imeAction = imeAction),
        keyboardActions = KeyboardActions(onNext = { onNext() }, onDone = { onDone() }),
        modifier = Modifier.fillMaxWidth().testTag(tag),
    )
}

@Composable
private fun PasswordField(
    value: String,
    onValueChange: (String) -> Unit,
    label: String,
    tag: String,
    error: String? = null,
    hint: String? = null,
    imeAction: ImeAction = ImeAction.Next,
    onNext: () -> Unit = {},
    onDone: () -> Unit = {},
) {
    val cs = MaterialTheme.colorScheme
    var visible by remember { mutableStateOf(false) }
    OutlinedTextField(
        value = value, onValueChange = onValueChange, label = { Text(label) },
        singleLine = true, isError = error != null,
        // 틀리면 빨간 글씨(isError), 맞으면(✓ 로 시작하는 안내) 초록 글씨 (12/5 챈).
        supportingText = (error ?: hint)?.let { msg -> { Text(msg, color = if (error == null && msg.startsWith("✓")) cs.success else Color.Unspecified) } },
        visualTransformation = if (visible) VisualTransformation.None else PasswordVisualTransformation(),
        trailingIcon = {
            TextButton(onClick = { visible = !visible }) { Text(if (visible) tr("숨기기", "Hide") else tr("보기", "Show"), fontSize = 12.sp) }
        },
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = imeAction),
        keyboardActions = KeyboardActions(onNext = { onNext() }, onDone = { onDone() }),
        modifier = Modifier.fillMaxWidth().testTag(tag),
    )
}

/** 피아노·드럼·베이스·기타·보컬 중 여러 개 고르기. */
@Composable
private fun PartChips(selected: Set<String>, onToggle: (String) -> Unit) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        Demo.PARTS.forEach { inst ->
            InstrumentChip(inst, inst in selected, Modifier.weight(1f)) { onToggle(inst) }
        }
    }
}

@Composable
private fun InstrumentChip(inst: String, on: Boolean, modifier: Modifier, onClick: () -> Unit) {
    val cs = MaterialTheme.colorScheme
    val shape = RoundedCornerShape(14.dp)
    val fg = if (on) cs.onPrimary else cs.onSurface
    Column(
        modifier
            .then(if (on) Modifier.raisedPrimary(shape, cs) else Modifier.raised(shape, cs, lift = 5.dp))
            .clickable(onClick = onClick)
            .padding(vertical = 10.dp)
            .testTag("instrument_$inst"),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        // 고르면 그림도 글자와 같은 색으로 바뀐다.
        InstrumentIcon(inst, fg, size = 26.dp)
        Spacer(Modifier.height(2.dp))
        Text(Demo.kor(inst), fontSize = 12.sp, fontWeight = FontWeight.Bold, color = fg, maxLines = 1)
    }
}

@Composable
private fun AgreementRow(
    label: String,
    checked: Boolean,
    tag: String,
    bold: Boolean = false,
    onView: (() -> Unit)? = null,
    onChange: (Boolean) -> Unit,
) {
    Row(
        Modifier.fillMaxWidth().clickable { onChange(!checked) }.testTag(tag),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Checkbox(checked = checked, onCheckedChange = onChange)
        Text(label, fontWeight = if (bold) FontWeight.Bold else FontWeight.Normal, modifier = Modifier.weight(1f))
        if (onView != null) TextButton(onClick = onView) { Text(tr("보기", "View"), fontSize = 13.sp) }
    }
}

@Composable
private fun InfoRow(label: String, value: String) {
    val cs = MaterialTheme.colorScheme
    Box(
        Modifier.fillMaxWidth().padding(vertical = 4.dp)
            .card(RoundedCornerShape(14.dp), cs).padding(16.dp),
    ) {
        Column {
            Text(label, fontSize = 12.sp, color = cs.onSurfaceVariant)
            Spacer(Modifier.height(2.dp))
            Text(value, fontWeight = FontWeight.Bold)
        }
    }
}

// 처음 켤 때 동의한 이용 약관과 같은 내용 (Onboarding.kt termsItems). 정식 약관은 서비스 공개 전에 따로 작성해야 한다.
private fun terms() = tr("서비스 이용약관", "Terms of service") to
    com.team3.rocky.termsItems().joinToString("\n\n") { "${it.title}\n${it.body}" }

// 이용 약관 6조와 같은 내용을 항목별로 (베타 계획 3.6절, 11/28). 약관 6조를 바꾸면 여기도 같이 바꾼다.
internal fun privacy() = if (AppSettings.lang == Lang.EN) "Privacy policy" to """
    • What we collect
      - At sign-up: email, password (stored encrypted so it can't be recovered), nickname, time of agreement
      - Optional: profile photo, the instruments you play in a band, problem reports you send (and a contact if you leave one)
      - While you use the app: a device identifier (stored in a form that can't be turned back, to keep one account on one phone), song titles and job records (processing time, result, failure reason, mode, instruments chosen), ratings and comments, app usage records (screens and features used, and when), device model, OS version and app version, app error reports (crashes and freezes)
    • Why: to identify you and log you in, keep your library and band sharing, keep one account on one phone, and improve the service (analysing job records, ratings, usage and errors)
    • Sent outside ROCKY: app error reports and device details are sent to Google (Firebase Crashlytics) and processed there for error analysis.
    • Reporting: anything reported outside ROCKY is only statistics that do not identify anyone.
    • How long: until you delete your account
    • Your account is stored on the ROCKY server so you can log in on any phone and share scores with your band.
    • You may refuse, but then you can't sign up.
""".trimIndent() else "개인정보 수집·이용" to """
    • 수집 항목
      - 가입할 때: 이메일, 비밀번호(복원할 수 없는 형태로 암호화해 저장), 닉네임, 약관 동의 시각
      - 선택: 프로필 사진, 밴드에서 연주하는 악기, 보낸 문제 신고 내용(적은 경우 연락처)
      - 앱을 쓰는 동안: 기기 식별값(되돌릴 수 없는 형태로 바꿔 저장, 한 계정 한 기기 로그인 확인용), 곡 이름과 작업 기록(처리 시간·결과·실패 이유·모드·고른 악기), 별점·의견, 앱 사용 기록(쓴 화면·기능과 시각), 기기 모델·OS 버전·앱 버전, 앱 오류 기록(갑자기 꺼짐·응답 없음)
    • 이용 목적: 회원 식별과 로그인, 보관함·밴드 공유 제공, 한 계정 한 기기 로그인, 서비스 품질 개선(작업 기록·별점·사용 기록·오류 분석)
    • 외부 전송: 앱 오류 기록과 기기 정보는 오류 분석을 위해 Google(Firebase Crashlytics)로 전송되어 처리됩니다.
    • 결과 공개: 분석 결과를 밖에 알릴 때는 개인을 알아볼 수 없는 통계로만 알립니다.
    • 보관 기간: 회원 탈퇴 시까지
    • 회원 정보는 ROCKY 서버에 저장되어, 다른 휴대폰에서 로그인하고 밴드와 악보를 공유하는 데 쓰입니다.
    • 동의를 거부할 수 있으나, 거부하면 가입할 수 없습니다.
""".trimIndent()
