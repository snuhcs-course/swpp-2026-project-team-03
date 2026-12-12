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
                Text(status.state == "complete" ? "100%" : "\(percent)%").bold().monospacedDigit()
            }
            ProgressView(value: status.state == "complete" ? 1.0 : Double(percent) / 100)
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
enum JobAlerts {
    static let identifier = "com.team3.rocky.checkscores"

    static func authorize() async {
        let center = UNUserNotificationCenter.current()
        if await center.notificationSettings().authorizationStatus == .notDetermined {
            _ = try? await center.requestAuthorization(options: [.alert, .sound])
        }
    }

    static func schedule() {
        let request = BGAppRefreshTaskRequest(identifier: identifier)
        request.earliestBeginDate = Date().addingTimeInterval(90)
        try? BGTaskScheduler.shared.submit(request)
    }

    static func announce(_ job: Pending, owner: Int) async {
        let key = "score-ready-\(owner)-\(job.id)"
        guard !UserDefaults.standard.bool(forKey: key) else { return }
        UserDefaults.standard.set(true, forKey: key)
        let content = UNMutableNotificationContent()
        content.title = tr("악보가 완성됐어요", "Your score is ready")
        content.body = job.title
        content.sound = .default
        try? await UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: key, content: content, trigger: nil))
    }

    // iOS chooses the refresh time. Never infer completion from a predicted ETA.
    static func checkSavedJobs() async {
        let api = API(key: Vault.read("key"), token: Vault.read("token"))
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
