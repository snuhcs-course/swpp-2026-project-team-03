import SwiftUI
import RockyKit

func tr(_ ko: String, _ en: String) -> String {
    UserDefaults.standard.bool(forKey: "english") ? en : ko
}

let instruments = ["piano", "drums", "bass", "guitar", "guitar2"]
func partName(_ key: String) -> String {
    if key == "band" { return tr("밴드 전체", "Full band") }
    switch key {
    case "guitar_1": return tr("기타 1", "Guitar 1")
    case "guitar_2", "guitar2": return tr("기타 2", "Guitar 2")
    case "guitar": return tr("기타", "Guitar")
    case "piano": return tr("피아노", "Piano")
    case "drums": return tr("드럼", "Drums")
    case "bass": return tr("베이스", "Bass")
    case "vocal": return tr("보컬", "Vocals")
    default: return key
    }
}

struct Account: Codable {
    let id: Int
    let email, nickname: String
    let instruments: [String]
    let settings: Settings?
    struct Settings: Codable { let dark: Bool?; let lang: String? }
}

struct AuthResult: Decodable { let token: String; let user: Account }

@MainActor
final class Session: ObservableObject {
    @Published var user: Account?
    @Published var api = API(key: Vault.read("key"), token: Vault.read("token"))
    @Published var error: String?
    @Published var busy = false
    @Published var dark = UserDefaults.standard.object(forKey: "dark") as? Bool ?? true {
        didSet { UserDefaults.standard.set(dark, forKey: "dark") }
    }
    @Published var english = UserDefaults.standard.bool(forKey: "english") {
        didSet {
            UserDefaults.standard.set(english, forKey: "english")
            Language.shared.useEnglish(enabled: english)
        }
    }

    func perform(_ work: @escaping @MainActor () async throws -> Void) {
        guard !busy else { return }
        busy = true
        Task {
            defer { busy = false }
            do { try await work() } catch { handle(error) }
        }
    }

    func handle(_ problem: Error) {
        if Task.isCancelled { return }
        if let expired = problem as? SessionExpired {
            guard expired.token == api.token else { return }
            clear()
            error = tr("다시 로그인해 주세요", "Sign in again")
        } else { error = displayError(problem) }
    }

    func clear() {
        do { try Vault.save("token", ""); try Vault.save("cachedUser", "") } catch { self.error = displayError(error) }
        api = API(key: api.key, token: "")
        user = nil
    }

    func restore() async throws {
        let current = api
        guard !current.token.isEmpty else { return }
        let me: Account
        do {
            let fetched: Account = try await current.get("/me")
            guard current.token == api.token else { return }
            let data = try JSONEncoder().encode(fetched)
            try Vault.save("cachedUser", String(decoding: data, as: UTF8.self))
            me = fetched
        } catch let problem as SessionExpired {
            throw problem
        } catch let problem as RockyError {
            throw problem
        } catch {
            guard let cached = try? JSONDecoder().decode(Account.self, from: Data(Vault.read("cachedUser").utf8)) else { throw error }
            me = cached
        }
        guard current.token == api.token else { return }
        if let value = me.settings?.dark { dark = value }
        if let value = me.settings?.lang { english = value == "en" }
        user = me
    }
}

@main
struct RockyApp: App {
    @StateObject private var session = Session()
    var body: some Scene {
        WindowGroup {
            Group {
                if let user = session.user {
                    Home(user: user).id(user.id)
                } else { Login() }
            }
            .environmentObject(session)
            .tint(Color(red: 1, green: 0.42, blue: 0.17))
            .preferredColorScheme(session.dark ? .dark : .light)
            .disabled(session.busy)
            .overlay { if session.busy { ProgressView().padding().background(.regularMaterial, in: Capsule()) } }
            .alert("ROCKY", isPresented: Binding(get: { session.error != nil }, set: { if !$0 { session.error = nil } })) {
                Button("OK") { session.error = nil }
            } message: { Text(session.error ?? "") }
            .task {
                Language.shared.useEnglish(enabled: session.english)
                do { try await session.restore() } catch { session.handle(error) }
            }
        }
        .backgroundTask(.appRefresh("com.team3.rocky.checkscores")) {
            await JobAlerts.checkSavedJobs()
        }
    }
}

struct PartsPicker: View {
    @AppStorage("english") private var english = false
    @Binding var parts: [String]
    var choices = instruments
    var solo = false

    var body: some View {
        ForEach(choices, id: \.self) { part in
            Button {
                if parts.contains(part) {
                    parts.removeAll { $0 == part || (part == "guitar" && $0 == "guitar2") }
                } else {
                    if solo { parts = [] }
                    if part == "guitar2" && !parts.contains("guitar") { parts.append("guitar") }
                    parts.append(part)
                }
                parts = choices.filter(parts.contains)
            } label: {
                HStack {
                    Text(partName(part)).id(english).foregroundStyle(.primary)
                    Spacer()
                    Image(systemName: parts.contains(part) ? "checkmark.circle.fill" : "circle")
                }
            }
        }
    }
}

struct Login: View {
    @EnvironmentObject var s: Session
    @State private var email = ""
    @State private var password = ""
    @State private var nickname = ""
    @State private var code = ""
    @State private var key = Vault.read("key")
    @State private var parts = [String]()
    @State private var mode = 0
    @State private var force = false
    @State private var sent = false
    @State private var confirm = ""
    @State private var age = false
    @State private var terms = false
    @State private var privacy = false
    @State private var verification = true
    @State private var optionsKey = Vault.read("key")
    @State private var resetEnabled = true

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Text("★ ROCKY").font(.largeTitle.bold()).foregroundStyle(.orange)
                    Text(tr("어떤 곡이든, 우리 밴드 악보로.", "Any song, arranged for your band."))
                    Picker("", selection: $mode) {
                        Text(tr("로그인", "Sign in")).tag(0)
                        Text(tr("회원가입", "Sign up")).tag(1)
                        if resetEnabled { Text(tr("비밀번호 재설정", "Reset")).tag(2) }
                    }.pickerStyle(.segmented)
                    TextField(tr("이메일", "Email"), text: $email).keyboardType(.emailAddress)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                    SecureField(tr("비밀번호", "Password"), text: $password)
                    if mode == 0 {
                        Toggle(tr("다른 기기 로그아웃", "Sign out other device"), isOn: $force)
                    } else {
                        if mode == 1 { TextField(tr("닉네임", "Nickname"), text: $nickname) }
                        SecureField(tr("비밀번호 확인", "Confirm password"), text: $confirm)
                        if verification || mode == 2 {
                        Button(sent ? tr("코드 다시 받기", "Resend code") : tr("인증 코드 받기", "Send code")) {
                            s.perform {
                                _ = try await configured().data("/auth/email-code", "POST",
                                    ["email": email.trimmingCharacters(in: .whitespacesAndNewlines), "purpose": mode == 2 ? "reset" : "signup"])
                                sent = true
                            }
                        }
                        if sent { Text(tr("메일에서 인증 코드를 확인해 주세요.", "Check your email for the code.")).font(.footnote) }
                        TextField(tr("인증 코드", "Verification code"), text: $code).keyboardType(.numberPad)
                        }
                    }
                }
                if mode == 1 {
                    Section(tr("필수 동의", "Required agreements")) {
                        Toggle(tr("만 14세 이상", "I am at least 14"), isOn: $age)
                        DisclosureGroup(tr("이용약관 보기", "Terms of service")) {
                            Text(Agreements.shared.terms()).font(.footnote)
                        }
                        Toggle(tr("약관 동의", "Accept terms"), isOn: $terms)
                        DisclosureGroup(tr("개인정보 수집·이용", "Privacy policy")) {
                            Text(Agreements.shared.privacyText()).font(.footnote)
                            Text(tr("이 iOS 빌드는 Firebase Crashlytics와 앱 사용 이벤트를 전송하지 않습니다.", "This iOS build does not send Crashlytics reports or app usage events.")).font(.footnote)
                        }
                        Toggle(tr("개인정보 수집·이용 동의", "Accept privacy policy"), isOn: $privacy)
                    }
                    Section(tr("내 악기", "My instruments")) {
                        PartsPicker(parts: $parts, choices: ["piano", "drums", "bass", "guitar", "vocal"])
                    }
                }
                Button(tr("계속", "Continue")) { submit() }
                    .disabled(email.isEmpty || password.isEmpty)
                Section(tr("서버 설정", "Server")) {
                    Text(API.host).font(.caption)
                    SecureField("ROCKY API Key", text: $key).textInputAutocapitalization(.never)
                    Text(tr("팀에서 받은 API 키를 입력하고 연결을 확인해 주세요.", "Enter your team's API key and check the connection.")).font(.footnote)
                    Button(tr("연결 확인", "Check connection")) {
                        s.perform {
                            _ = try await configured().data("/auth/options")
                            s.error = tr("연결됐어요", "Connected")
                        }
                    }
                    Toggle("English", isOn: $s.english)
                }
            }
            .task(id: optionsKey) {
                struct Options: Decodable { let email_verification, password_reset: Bool }
                guard !optionsKey.isEmpty else { return }
                if let config: Options = try? await API(key: optionsKey, token: "").get("/auth/options") {
                    verification = config.email_verification
                    resetEnabled = config.password_reset
                }
            }
            .onChange(of: email) { _, _ in sent = false; code = "" }
            .onChange(of: mode) { _, _ in sent = false; code = ""; force = false }
        }
    }

    func configured() throws -> API {
        let value = key.trimmingCharacters(in: .whitespacesAndNewlines)
        optionsKey = value
        try Vault.save("key", value)
        return API(key: value, token: "")
    }

    func submit() {
        s.perform {
            let api = try configured()
            let validator = SignUpValidator.shared
            if let message = validator.emailError(email: email) { throw RockyError(message) }
            if mode != 0 {
                if let message = validator.passwordError(password: password) { throw RockyError(message) }
                if let message = validator.passwordConfirmError(password: password, confirm: confirm) { throw RockyError(message) }
            }
            if mode == 1 {
                if let message = validator.nicknameError(nickname: nickname, typing: false) { throw RockyError(message) }
                guard age && terms && privacy else { throw RockyError(tr("필수 약관에 동의해 주세요", "Check required agreements")) }
            }
            var device = Vault.read("installation")
            if device.isEmpty {
                device = UUID().uuidString
                try Vault.save("installation", device)
            }
            var fields: [String: Any] = ["email": validator.normalizeEmail(email: email), "password": password, "device": device]
            if mode == 2 {
                fields["code"] = code
                _ = try await api.data("/auth/password-reset", "POST", fields)
                mode = 0
                password = ""
                return
            }
            if mode == 1 {
                fields["nickname"] = nickname
                fields["instruments"] = parts
                fields["code"] = code
            } else { fields["force"] = force }
            let login: AuthResult = try await api.get(mode == 1 ? "/auth/signup" : "/auth/login", "POST", fields)
            try Vault.save("cachedUser", "")
            try Vault.save("token", login.token)
            s.api = API(key: api.key, token: login.token)
            s.user = login.user
            try await s.restore()
        }
    }
}
