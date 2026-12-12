import SwiftUI
import RockyKit

func tr(_ ko: String, _ en: String) -> String {
    UserDefaults.standard.bool(forKey: "english") ? en : ko
}

let instruments = ["piano", "drums", "bass", "guitar", "guitar2"]
func partName(_ key: String) -> String {
    if key == "band" { return tr("밴드 전체", "Full band") }
    return Demo.shared.kor(i: key)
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
        } else { error = problem.localizedDescription }
    }

    func clear() {
        do { try Vault.save("token", "") } catch { self.error = error.localizedDescription }
        api = API(key: api.key, token: "")
        user = nil
    }

    func restore() async throws {
        let current = api
        guard !current.token.isEmpty else { return }
        let me: Account = try await current.get("/me")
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
    }
}

struct PartsPicker: View {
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
                    Text(partName(part)).foregroundStyle(.primary)
                    Spacer()
                    Image(systemName: parts.contains(part) ? "checkmark.circle.fill" : "circle")
                }
            }
        }
    }
}

struct Login: View {
    @EnvironmentObject var s: Session
    @State private var email = "", password = "", nickname = "", code = ""
    @State private var key = Vault.read("key")
    @State private var parts = [String]()
    @State private var mode = 0
    @State private var force = false
    @State private var sent = false

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Text("★ ROCKY").font(.largeTitle.bold()).foregroundStyle(.orange)
                    Text(tr("어떤 곡이든, 우리 밴드 악보로.", "Any song, arranged for your band."))
                    Picker("", selection: $mode) {
                        Text(tr("로그인", "Sign in")).tag(0)
                        Text(tr("회원가입", "Sign up")).tag(1)
                        Text(tr("비밀번호 재설정", "Reset")).tag(2)
                    }.pickerStyle(.segmented)
                    TextField(tr("이메일", "Email"), text: $email).keyboardType(.emailAddress)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                    SecureField(tr("비밀번호", "Password"), text: $password)
                    if mode == 0 {
                        Toggle(tr("다른 기기 로그아웃", "Sign out other device"), isOn: $force)
                    } else {
                        if mode == 1 { TextField(tr("닉네임", "Nickname"), text: $nickname) }
                        Button(sent ? tr("코드 다시 받기", "Resend code") : tr("인증 코드 받기", "Send code")) {
                            s.perform {
                                _ = try await configured().data("/auth/email-code", "POST",
                                    ["email": email, "purpose": mode == 2 ? "reset" : "signup"])
                                sent = true
                            }
                        }
                        TextField(tr("인증 코드", "Verification code"), text: $code).keyboardType(.numberPad)
                    }
                }
                if mode == 1 {
                    Section(tr("내 악기", "My instruments")) {
                        PartsPicker(parts: $parts, choices: ["piano", "drums", "bass", "guitar", "vocal"])
                    }
                }
                Button(tr("계속", "Continue")) { submit() }
                    .disabled(email.isEmpty || password.isEmpty)
                Section(tr("서버 설정", "Server")) {
                    Text(API.host).font(.caption)
                    SecureField("ROCKY API Key", text: $key)
                    Button(tr("연결 확인", "Check connection")) {
                        s.perform {
                            _ = try await configured().data("/auth/options")
                            s.error = tr("연결됐어요", "Connected")
                        }
                    }
                    Toggle("English", isOn: $s.english)
                }
            }
            .onChange(of: mode) { _, _ in sent = false; code = ""; force = false }
        }
    }

    func configured() throws -> API {
        let value = key.trimmingCharacters(in: .whitespacesAndNewlines)
        try Vault.save("key", value)
        return API(key: value, token: "")
    }

    func submit() {
        s.perform {
            let api = try configured()
            var fields: [String: Any] = ["email": email, "password": password, "device": "iOS"]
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
            try Vault.save("token", login.token)
            s.api = API(key: api.key, token: login.token)
            s.user = login.user
            try await s.restore()
        }
    }
}

struct Home: View {
    @EnvironmentObject var s: Session
    let user: Account
    var body: some View {
        NavigationStack {
            Form {
                Text(user.nickname)
                Button(tr("로그아웃", "Sign out")) {
                    s.perform {
                        _ = try? await s.api.data("/auth/logout", "POST", [:])
                        s.clear()
                    }
                }
            }.navigationTitle("ROCKY")
        }
    }
}
