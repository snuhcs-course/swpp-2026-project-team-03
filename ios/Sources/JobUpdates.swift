import SwiftUI
import RockyKit
import UserNotifications
import BackgroundTasks

struct Transfer: Identifiable {
    let id = UUID()
    let source: URL
    let fields: [String: String]
    var title: String { fields["title"] ?? "" }
    var failure: String?
}

struct JobMeter: View {
    let status: JobState
    @State private var meter = MobileProgress()
    @State private var percent = 1
    @State private var eta = -1
    @State private var step = 0

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                if status.state == "queued" {
                    Text(tr("순서를 기다리는 중", "Waiting in queue"))
                    if let n = status.queue_position { Text("#\(n)") }
                } else {
                    Text((step > 0 ? "\(step)/4 " : "") + ProgressLabels.shared.title(stage: status.stage ?? "", state: status.state))
                }
                Spacer()
                Text(status.state == "complete" ? "100%" : "\(percent)%").bold().monospacedDigit().foregroundStyle(rockyOrange)
            }
            GeometryReader { bounds in
                let fraction = status.state == "complete" ? 1.0 : Double(percent) / 100
                Deck(lit: true, radius: 6).frame(width: max(6, bounds.size.width * fraction))
            }.frame(height: 9).background(Deck(radius: 6, inset: true))
                .accessibilityLabel(tr("진행률", "Progress"))
            if status.state != "complete" && status.state != "queued" {
                Text(eta < 0 ? tr("남은 시간 계산 중", "Estimating time") :
                        ProgressLabels.shared.eta(seconds: Int32(clamping: eta))).font(.caption).foregroundStyle(.secondary)
            }
        }
        .onChange(of: status, initial: true) { _, value in
            meter.observe(stage: value.stage ?? "", completed: Int32(clamping: value.completed ?? 0),
                          total: Int32(clamping: value.total ?? 0), seconds: Int32(clamping: value.eta_sec ?? -1))
            eta = Int(meter.remaining)
            step = Int(meter.stepNumber)
        }
        .task {
            while !Task.isCancelled {
                withAnimation(.linear(duration: 0.45)) { percent = Int(meter.tick(delta: 0.5)) }
                try? await Task.sleep(for: .milliseconds(500))
            }
        }
    }
}

@MainActor
final class PushDelegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        return true
    }

    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken token: Data) {
        Task { await JobAlerts.bind(token) }
    }

    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: Error) {
        JobAlerts.registeredSession = nil
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler completion: @escaping (UNNotificationPresentationOptions) -> Void) {
        completion([.banner, .list, .sound])
    }
}

@MainActor
enum JobAlerts {
    static var registeredSession: String?
    static func registerIfAllowed() async {
        guard Bundle.main.object(forInfoDictionaryKey: "RockyPushEnabled") as? Bool == true,
              !Vault.read("token").isEmpty,
              await UNUserNotificationCenter.current().notificationSettings().authorizationStatus == .authorized else { return }
        UIApplication.shared.registerForRemoteNotifications()
    }

    static func bind(_ token: Data) async {
        let session = Vault.read("token")
        guard !session.isEmpty, let topic = Bundle.main.bundleIdentifier else { return }
        struct Reply: Decodable { let enabled: Bool }
        do {
            let data = try await API(token: session).data("/me/push", "PUT", [
                "token": token.map { String(format: "%02x", $0) }.joined(),
                "topic": topic, "lang": tr("ko", "en")
            ])
            let reply = try JSONDecoder().decode(Reply.self, from: data)
            if session == Vault.read("token") { registeredSession = reply.enabled ? session : nil }
        } catch {
            // A non-upgraded server can still use local notifications.
        }
    }

    static let identifier = "com.team3.rocky.checkscores"

    static func authorize() async {
        let center = UNUserNotificationCenter.current()
        if await center.notificationSettings().authorizationStatus == .notDetermined {
            _ = try? await center.requestAuthorization(options: [.alert, .sound])
        }
        await registerIfAllowed()
    }

    static func schedule() {
        let request = BGAppRefreshTaskRequest(identifier: identifier)
        request.earliestBeginDate = Date().addingTimeInterval(90)
        try? BGTaskScheduler.shared.submit(request)
    }

    @discardableResult
    static func announce(_ job: Pending, owner: Int) async -> Bool {
        let center = UNUserNotificationCenter.current()
        guard await center.notificationSettings().authorizationStatus == .authorized else { return false }
        if registeredSession == Vault.read("token") { return true }
        let delivered = await center.deliveredNotifications()
        if delivered.contains(where: { $0.request.content.userInfo["job_id"] as? String == job.id }) { return true }
        let key = "score-ready-\(owner)-\(job.id)"
        guard !UserDefaults.standard.bool(forKey: key) else { return true }
        let content = UNMutableNotificationContent()
        content.title = tr("악보가 완성됐어요", "Your score is ready")
        content.body = job.title
        content.sound = .default
        do {
            try await center.add(UNNotificationRequest(identifier: key, content: content, trigger: nil))
            UserDefaults.standard.set(true, forKey: key)
            return true
        } catch { return false }
    }

    // iOS chooses the refresh time. Never infer completion from a predicted ETA.
    static func checkSavedJobs() async {
        let api = API(token: Vault.read("token"))
        guard !api.token.isEmpty,
              let user = try? JSONDecoder().decode(Account.self, from: Data(Vault.read("cachedUser").utf8)),
              let data = UserDefaults.standard.data(forKey: "jobs-\(user.id)"),
              let jobs = try? JSONDecoder().decode([Pending].self, from: data), !jobs.isEmpty else { return }
        schedule()
        var pending = false
        for job in jobs where validJob(job.id) {
            guard !Task.isCancelled, api.token == Vault.read("token") else { return }
            let status: JobState? = try? await api.get("/jobs/" + job.id)
            if status?.state == "complete", api.token == Vault.read("token") {
                await announce(job, owner: user.id)
            } else if status?.state != "failed" && status?.state != "cancelled" { pending = true }
        }
        if !pending { BGTaskScheduler.shared.cancel(taskRequestWithIdentifier: identifier) }
    }
}
