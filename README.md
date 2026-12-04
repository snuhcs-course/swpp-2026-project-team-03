# ROCKY — Working Demo (Iteration 5 · Release and Beta Testing)

> 어떤 곡이든, 우리 밴드 악보로.
> 밴드 곡을 올리면 우리 밴드 악기(또는 내 악기 하나)의 악보와 음원을 만들어 주는 안드로이드 앱입니다.
> 올린 음원은 ROCKY 서버를 거쳐 SGS GPU에서 AI 파이프라인으로 처리되고, 만들어진 악보(PDF)와 음원(MP3)을 앱에서 보고 들으며 밴드와 공유합니다.

Team 3 (영양실조) · 김채연, 박재욱, 조수빈, 홍순형

Iteration 5에서는 앱을 **원스토어에 출시**하고, 베타 테스트(12/7–12/11)에 필요한 **계정 기능, 사용 기록(텔레메트리), 문제 신고**를 넣었습니다. UAT 2차(11/23)와 알파 테스트(11/30)에서 나온 문제를 고쳤습니다.

- 이 브랜치는 `app/my-band`의 `cd42930`(2026-12-04, PR #89 병합)에서 만들었습니다.
- AI 파이프라인 기준 커밋: [`ml/unified-pipeline`](https://github.com/snuhcs-course/swpp-2026-project-team-03/tree/ml/unified-pipeline) `7f71cef`(2026-12-03, PR #87 병합).

---

## 1. How to run

### 개발·실행 환경

| 항목 | 버전·요구사항 |
|---|---|
| IDE | Android Studio 2026.1.3 (build AI-261.26222.65.2613.15948027), 내장 JDK(JBR) 25.0.2 |
| 빌드 | Gradle Wrapper 9.5.0, Android Gradle Plugin 9.3.3 |
| 언어 / UI | Kotlin 2.2.10, Jetpack Compose (Material 3, BOM 2026.02.01), Java 11 소스 호환성 |
| Android SDK | compile/target SDK 37, min SDK 26 (Android 8) |
| 실행 기기 | API 26 이상 Android 기기 또는 에뮬레이터. 팀 시연 기기: Galaxy S22, Galaxy S23 Ultra. 확인한 에뮬레이터: Medium Phone, Android 16 (API 36, arm64-v8a) |
| 서버 | Python 3.12, FastAPI + SQLite (`server/`), SGS 팀 워크스페이스(gpu22)의 CPU Pod `rocky-api` |
| AI 파이프라인 | 곡마다 SGS GPU Pod(`rocky-midi-*`, NVIDIA A100)와 CPU Pod(`rocky-pdf-*`)를 `rocky-api`가 직접 만들어 처리 |
| 공개 주소 | `https://team3.swpp-2026-b.snu.ac.kr` (팀 서버 nginx → SSH 역방향 터널 → `rocky-api`) |
| 공개 주소를 잇는 노트북 | macOS, kubectl + kubelogin, OpenSSH. 학교 네트워크(또는 VPN)에서 `kubectl port-forward`와 SSH 터널을 켜 둠 |

### 실행 방법

**A. 폰에서 바로 써 보기 (USB 필요 없음)**

1. 원스토어에서 ROCKY를 설치합니다(심사 통과 2026-11-25). 또는 팀에게 APK를 받아 설치합니다(처음이면 "출처를 알 수 없는 앱" 설치 허용).
2. 앱을 열고 이메일로 회원가입합니다. 이메일로 받은 인증번호를 넣어야 가입됩니다. 와이파이·LTE 어디서든 됩니다.
3. 홈에서 **밴드 합주용**(우리 밴드 악기) 또는 **개인 연습용**(내 악기 하나)을 고릅니다 → 악기를 고르고 → 곡(MP3·WAV·FLAC·OGG)을 올립니다 → **악보 만들기 시작**.
4. **만드는 중** 탭에서 단계·퍼센트·남은 시간을 보다가, 완료되면 결과를 엽니다. 완료된 곡은 **보관함**에 자동으로 저장됩니다. GPU가 비어 있으면 3분 곡이 약 5분 걸립니다.

**B. 소스에서 빌드하기**

1. 저장소를 받고 이 브랜치로 바꿉니다.
   ```bash
   git clone https://github.com/snuhcs-course/swpp-2026-project-team-03.git
   cd swpp-2026-project-team-03
   git switch iteration-5-demo
   ```
2. 서버 주소와 API 키를 넣습니다. 키는 Git에 올리지 않으니 팀에게 개인 메시지로 받습니다. `local.properties`(커밋하지 않음)에 적거나 Gradle 속성으로 넘깁니다.
   ```properties
   # local.properties
   rocky.serverUrl=https://team3.swpp-2026-b.snu.ac.kr
   rocky.apiKey=<팀에게 받은 키>
   ```
   ```bash
   ./gradlew assembleDebug -Procky.serverUrl=https://team3.swpp-2026-b.snu.ac.kr -Procky.apiKey=<팀에게 받은 키>
   ```
3. Android Studio에서 저장소 루트를 열고 Gradle Sync 후 `app`을 실행합니다. 로그인 화면 아래 **연결 설정**에서 연결 상태를 확인할 수 있고, 여기에 저장한 주소·키가 빌드 값보다 우선합니다.

**C. 서버 운영 (팀원용)**

- 서버(`rocky-api`)와 데이터는 SGS 워크스페이스에 올라가 있습니다. 공개 주소를 열어 두려면 노트북 한 대가 학교 네트워크에서 `kubectl port-forward`와 SSH 터널을 켜 두어야 합니다. 순서와 문제 해결은 [`server/deploy/README.md`](server/deploy/README.md)에 있습니다.
- Iteration 3까지 필요했던 노트북 agent는 이제 쓰지 않습니다. `rocky-api`가 워크스페이스 서비스 계정으로 GPU·PDF Pod를 직접 만들기 때문에, 노트북이 꺼져도 이미 시작한 곡은 끝까지 처리됩니다.
- 처음 설정(kubeconfig, API 키 Secret, 팀 서버 nginx)은 [`server/deploy/README.md`](server/deploy/README.md)와 [`server/DEPLOY_ko.md`](server/DEPLOY_ko.md)를 봅니다.

AI 파이프라인 코드는 앱과 git 기록이 이어져 있지 않아 이 브랜치에 넣지 않았습니다. 파이프라인은 [`ml/unified-pipeline`](https://github.com/snuhcs-course/swpp-2026-project-team-03/tree/ml/unified-pipeline)의 `ml/pipeline/`, 박자 정렬은 [`main`](https://github.com/snuhcs-course/swpp-2026-project-team-03/tree/main)의 `ml/beat_align/`, 기타·베이스 TAB은 [`ml/guitar-tab`](https://github.com/snuhcs-course/swpp-2026-project-team-03/tree/ml/guitar-tab)의 `ml/guitar_tab/`에 있습니다.

---

## 2. What this demo demonstrates

### 구현한 화면과 사용자 흐름

하단 탭은 **홈 / 만드는 중 / 보관함 / 내 밴드** 네 개입니다.

| # | 화면 | 기능 |
|---|---|---|
| 0 | 회원가입 · 로그인 · 내 정보 | 서버 계정(이메일), 약관 동의, 첫 실행 안내 슬라이드, 프로필 사진, 닉네임 수정, 로그아웃(만드는 중인 곡이 있으면 경고), 한국어/영어 |
| 1 | 홈 | **밴드 합주용** / **개인 연습용** 선택, "이렇게 만들어요" 안내 |
| 2 | 악기 선택 | 밴드 합주용: 피아노·드럼·베이스·기타(1~2대) 여러 개. 개인 연습용: 악기 하나. 원곡 구성은 묻지 않고 ROCKY가 곡을 듣고 판단 |
| 3 | 곡 올리기 | MP3·WAV·FLAC·OGG. 깨진 파일, 오디오가 아닌 파일, 30초 이하 파일은 올리기 전에 바로 안내. 곡 이름 수정 |
| 4 | 만드는 중 | 단계·퍼센트·남은 시간, 앞 곡을 기다리는 중이면 "대기 중", 취소, 완료·실패 알림. 실패하면 이유를 보여 주고 연결 문제일 때만 다시 시도 |
| 5 | 결과 | 전체 악보와 악기별 악보(PDF, 기타·베이스는 TAB 포함), 악기별 음원 재생. 재생 중인 마디 칠하기와 자동 넘김, 쪽 넘기기, 두 손가락 확대, 전체 화면, 키 바꾸기, AI가 만든 파트(✨) 표시, 사용 안내, 마지막 쪽 뒤 별점과 의견 |
| 6 | 보관함 | 완료된 곡 자동 저장. 선택 모드에서 여러 곡을 밴드에 공유하거나 삭제, 이름 바꾸기 |
| 7 | 내 밴드 | 밴드 만들기·참여(초대 코드), 최대 8명, 멤버마다 여러 악기, 밴드에 공유된 악보 보기 |

### Iteration 5에서 바뀐 점

**출시와 계정**
- 원스토어 심사를 통과했습니다(2026-11-25). 앱은 공개 HTTPS 주소로 서버에 연결됩니다 (PR #49, #51, #60).
- 회원가입 때 **이메일 인증번호**를 다시 받습니다. 없는 주소로 계정이 만들어지는 문제 때문입니다 (PR #73).
- **회원탈퇴**를 넣었습니다 (PR #72).
- 보관함과 프로필 설정이 **계정을 따라 다른 폰으로 옮겨지고**, 한 계정은 한 번에 한 폰에서만 로그인됩니다 (PR #55, #70).

**베타 테스트 준비: 사용 기록과 문제 신고**
- 서버가 곡마다 단계별 시간, 결과, 실패 이유를 기록합니다 (PR #69, #71, #78).
- 앱이 화면 이동과 주요 동작을 서버로 보냅니다 (I5, PR #88, #91).
- 앱이 강제 종료되면 Firebase Crashlytics로 그때의 화면 이름과 함께 기록됩니다 (I7, PR #89).
- 악보의 ⋮ 메뉴와 내 정보에서 **문제 신고**를 할 수 있고, 신고는 그 곡의 작업 기록과 함께 저장됩니다 (PR #67).
- 개인정보 안내와 약관(3판)에 수집하는 기록을 적고 동의를 받습니다 (PR #61).
- 서버 상태를 확인하고 이상이 생기면 Slack으로 알립니다 (PR #86).

**UAT 2차와 알파 테스트 반영**
- 결과 화면: 마디를 탭하면 그 마디부터 재생하고 (PR #77), 곡 중간에 박자가 바뀌면 안내합니다 (PR #57).
- 넓은 화면과 폴더블 폰에서 두 쪽을 함께 봅니다 (PR #52). 쪽 번호로 바로 이동할 수 있습니다.
- UAT 2차 의견에 따라 기본값, 프로필 사진, 보관함 안내를 고쳤습니다 (PR #43, #47, #51). 곡별 동작은 보관함에서 각 곡의 ⋮ 메뉴로 옮겼습니다.
- 재생용 음원은 24시간 동안만 보관합니다 (PR #54).
- 기타 대수를 정하는 모델을 서버에 넣었습니다 (PR #76).

**서버와 AI 파이프라인**
- GPU 서버(gpu22)에서 최대 네 곡을 동시에 처리합니다 (PR #48, #50).
- 파이프라인(`ml/unified-pipeline`) 변경 사항은 다음과 같습니다.
  - 피아노·신스 악보에 코드 이름을 표시하고, 피아노는 양손 악보로 만듭니다.
  - 원곡 코드를 기준으로 건반 음을 보정합니다.
  - 밴드 악보의 기타·베이스를 한 성부로 정리해 쉼표를 줄였습니다.

### 시연 범위와 한계
- 베타 테스트는 2026-12-07부터 12-11까지입니다. 베타용 원스토어 업데이트는 12/6까지 올립니다.
- 처리할 곡이 네 곡보다 많으면 앞 곡이 끝날 때까지 "대기 중"으로 기다립니다.
- 서버 운영(공개 주소, 배포, 로그)은 [`server/deploy/README.md`](server/deploy/README.md)에 있습니다.

---

## 3. Demo video

- Iteration 5 working demo: [TODO: 영상 링크]
- [Iteration 4 working demo](https://drive.google.com/file/d/1NBejZUPGWrlBinjzxhctGnso7HdQOWc5/view?resourcekey)
- [Iteration 3 working demo](https://drive.google.com/file/d/1mpPb0rXEK5a93LJj82WM1YPhiAR9aUGR/view?usp=sharing)
- [Iteration 2 working demo](https://drive.google.com/file/d/1wVii7g0WqUVoUHAEtb1jWcls4gWSXsjV/view?usp=sharing)

---

## 4. 테스트

```bash
./gradlew :app:testDebugUnitTest            # 앱 단위 테스트 (마디 위치·악보 따라가기·입력 검사·서버 응답 처리 등)
./gradlew :app:connectedDebugAndroidTest    # 에뮬레이터 필요: 화면 흐름, 서버 연결 e2e
cd server && pip install -r requirements-dev.txt && pytest -q   # 서버 API
```

에뮬레이터 테스트는 실제 서버 코드에 가짜 파이프라인(`server/tests/ci_fake_pipeline.py`)을 붙여 업로드부터 결과 화면까지 확인합니다. 시작할 때 기기의 앱 데이터를 지우므로, 직접 쓰는 계정이 있는 기기에서는 돌리지 마세요.

## 5. 코드 구조

```
app/src/main/java/com/team3/rocky/
├─ RockyApp.kt         화면 이동, 하단 탭, 홈·악기 선택·곡 올리기·만드는 중·보관함
├─ ResultScreens.kt    결과 화면 (악보 보기, 재생, 마디 칠하기, 키 바꾸기, 별점)
├─ ScorePages.kt       악보 PDF를 한 쪽씩 그리고 기억해 두기
├─ score/              재생 시간 → 마디(MeasureClock), 서버 마디 위치(PrintedMeasures), 그림에서 마디선 찾기(ScoreLayout)
├─ server/             서버 API(RockyApi), 결과 내려받기·저장(ScoreStore)
├─ auth/  band/        회원, 밴드 (서버 DB)
└─ progress/           만드는 중 작업 목록, 진행률
server/
├─ rocky_server/       FastAPI 서버: 작업 큐, 결과 파일, 회원·밴드·별점 DB, GPU·PDF Pod 실행
├─ deploy/             공개 주소: 팀 서버 nginx 설정, SSH 터널, 운영 안내
└─ k8s/ws2/            SGS 워크스페이스에 올리는 rocky-api Pod
```
