package com.team3.rocky

/** 약관 한 조항. */
class TermsItem(val title: String, val body: String)

/** ROCKY 이용 약관 (회원가입의 '(필수) 서비스 이용약관' 보기에서 쓴다). */
fun termsItems() = listOf(
    TermsItem(
        tr("1. 개인 연습용으로만 써 주세요", "1. Personal practice only"),
        tr(
            "ROCKY로 만든 악보와 음원은 개인이나 동아리의 연습에만 쓸 수 있어요. 판매, 유료 배포, 광고, 공연·영상 수익 같은 상업적인 용도로는 쓸 수 없어요.",
            "Scores and audio made with ROCKY are for personal or club practice only. Don't sell them, distribute them for money, or use them in ads or paid performances and videos.",
        ),
    ),
    TermsItem(
        tr("2. 올리는 곡과 결과물의 책임은 사용자에게 있어요", "2. You are responsible for what you upload and how you use it"),
        tr(
            "직접 가지고 있거나 쓸 권리가 있는 음원만 올려 주세요. 곡을 올리고 만든 악보를 쓰고 나누는 데서 생기는 저작권 등 모든 책임은 사용자에게 있어요.",
            "Upload only audio you own or have the right to use. You are responsible for any copyright or other issues from uploading songs and using or sharing the scores.",
        ),
    ),
    TermsItem(
        tr("3. ROCKY는 채보를 돕는 도구예요", "3. ROCKY is a transcription aid"),
        tr(
            "악보는 올린 곡을 바탕으로 자동으로 옮겨 적은 것이고, 곡의 저작권은 원래 권리자에게 있어요. ROCKY는 새 작품을 창작하거나 곡에 대한 권리를 주장하지 않아요. 원곡에 없는 악기를 AI로 만든 파트(✨)도 원곡을 바탕으로 연습을 돕기 위한 것이에요.",
            "Scores are automatic transcriptions of the song you upload, and the song's copyright stays with its owners. ROCKY doesn't create new works or claim any rights in the song. AI-made parts (✨) are also based on the song and only meant to help you practice.",
        ),
    ),
    TermsItem(
        tr("4. 악보가 정확하지 않을 수 있어요", "4. Scores may contain mistakes"),
        tr(
            "자동으로 만든 악보라 틀린 음이나 박자가 있을 수 있어요. 연습하기 전에 원곡과 함께 확인해 주세요.",
            "Automatic scores can have wrong notes or rhythms. Please check them against the song.",
        ),
    ),
    TermsItem(
        tr("5. 파일은 이렇게 다뤄요", "5. How files are handled"),
        tr(
            "올린 곡 파일은 악보를 다 만들면 서버에서 지워요. 듣기용 음원(MP3)은 완성 후 24시간 동안만 두고 지워요. 만든 악보는 보관함과 밴드 공유를 위해 서버에 남고, 보관함에서 지우면 함께 지워져요 (밴드에 공유한 악보는 밴드에 남아요). 악보 파일은 휴대폰 밖으로 내보낼 수 없고 ROCKY 안에서만 볼 수 있어요.",
            "Uploaded song files are deleted from the server once the scores are made. Listening audio (MP3) is kept for 24 hours after a song is made, then deleted. Scores stay on the server for your library and band sharing, and go when you delete them from the library (scores shared with a band stay with the band). Scores can't be exported; you view them only in ROCKY.",
        ),
    ),
    TermsItem(
        tr("6. 이런 정보를 이런 목적으로 써요", "6. What we collect and why"),
        tr(
            "계정 정보(이메일·닉네임·프로필 사진)는 로그인과 밴드 기능에, 올린 곡과 만든 악보는 악보 만들기·보관함·밴드 공유에 써요. " +
                "서비스 품질 개선을 위해 곡마다 만든 시간·결과·실패 이유 같은 작업 기록, 별점·의견, 앱 사용 기록(어떤 화면과 기능을 언제 썼는지), " +
                "기기 모델·OS 버전·앱 버전, 앱 오류(갑자기 꺼짐·응답 없음) 기록을 계정과 함께 모아 분석해요. " +
                "앱 오류 기록과 기기 정보는 분석을 위해 Google(Firebase Crashlytics)로 보내져요. " +
                "분석 결과를 밖에 알릴 때는 개인을 알아볼 수 없는 통계로만 알려요. 자세한 항목은 회원가입의 '개인정보 수집·이용'에 있어요.",
            "Account details (email, nickname, profile photo) are used for sign-in and bands, and your uploads and scores for making scores, your library and band sharing. " +
                "To improve the service we collect, linked to your account, each song's job record (processing time, result, failure reason), your ratings and comments, " +
                "app usage records (which screens and features you used, and when), device model, OS version and app version, and app error reports (crashes and freezes). " +
                "App error reports and device details are sent to Google (Firebase Crashlytics) for analysis. " +
                "Anything reported outside ROCKY is only statistics that do not identify anyone. The full list is in 'Privacy policy' at sign-up.",
        ),
    ),
)


object Agreements {
    fun terms() = termsItems().joinToString("\n\n") { "${it.title}\n${it.body}" }
    fun privacyText() = privacy().second
}

fun privacy() = if (Language.current() == Lang.EN) "Privacy policy" to """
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
