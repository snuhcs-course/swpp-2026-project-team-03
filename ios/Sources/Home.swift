import SwiftUI
import RockyKit
import UniformTypeIdentifiers
import AVFoundation

struct Song: Codable, Identifiable {
    let work_id: Int64
    let title: String
    let instruments: [String]
    let date: String
    let job_id: String?
    let original: [String]?
    let personal: Bool?
    let shared_by_name: String?
    let id: Int64?

    var shareBody: [String: Any] {
        ["title": title, "work_id": work_id, "job_id": job_id ?? "",
         "instruments": instruments, "original": original ?? [], "date": date]
    }
}

struct Pending: Codable, Identifiable {
    let id: String
    let title: String
}

struct JobState: Decodable {
    let state: String
    let stage, error, message, note: String?
    let completed, total, eta_sec, queue_position: Int?
    let retryable: Bool?
}

struct Home: View {
    @EnvironmentObject var s: Session
    let user: Account
    @State private var works = [Song]()
    @State private var bands = [Summary]()
    @State private var jobs = [Pending]()
    @State private var tab = 0
    @State private var creating = false
    @State private var solo = false
    @State private var finished = Set<String>()
    @State private var preset = [String]()
    @State private var search = ""
    @State private var removing: Song?
    @State private var rename: Song?
    @State private var newTitle = ""
    @State private var offline = false
    @Environment(\.scenePhase) private var phase

    var folder: URL { libraryFolder(user.id) }
    var jobKey: String { "jobs-\(user.id)" }

    func refresh() async {
        do {
            let songs: [Song] = try await s.api.get("/me/works")
            works = songs
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try JSONEncoder().encode(songs).write(to: folder.appendingPathComponent("library.json"), options: .atomic)
            offline = false
            bands = try await s.api.get("/bands")
        } catch {
            offline = true
            s.handle(error)
        }
    }

    var body: some View {
        TabView(selection: $tab) {
            NavigationStack {
                Welcome(user: user) { personal in
                    solo = personal
                    preset = personal ? Array(user.instruments.filter(instruments.contains).prefix(1)) : []
                    creating = true
                }
                .navigationDestination(isPresented: $creating) {
                    CreateScore(preset: $preset, personal: solo) { job in
                        jobs.insert(job, at: 0)
                        creating = false
                        tab = 1
                    }
                }
            }.tag(0).tabItem { Label(tr("홈", "Home"), systemImage: "house") }
            NavigationStack {
                List {
                    ForEach(jobs) { progress($0) }
                    ForEach(works.filter { finished.contains($0.job_id ?? "") }, id: \.work_id) { song in
                        NavigationLink { ScoreView(song: song, owner: user.id) } label: { SongLabel(song: song) }
                    }
                }
                .overlay {
                    if jobs.isEmpty && finished.isEmpty {
                        ContentUnavailableView(tr("진행 중인 곡이 없어요", "No jobs in progress"), systemImage: "waveform")
                    }
                }
                .navigationTitle(tr("진행 상태", "Progress"))
            }.tag(1).tabItem { Label(tr("진행 상태", "Progress"), systemImage: "waveform") }.badge(jobs.count)
            NavigationStack {
                library
            }.tag(2).tabItem { Label(tr("보관함", "Library"), systemImage: "books.vertical") }
            NavigationStack {
                Bands(bands: bands, works: works, refresh: refresh) { parts in
                    preset = parts
                    solo = false
                    tab = 0
                    creating = true
                }
            }.tag(3).tabItem { Label(tr("내 밴드", "Bands"), systemImage: "person.3") }
        }
        .task {
            await purgeExpiredScores(in: folder)
            if let data = UserDefaults.standard.data(forKey: jobKey) {
                jobs = (try? JSONDecoder().decode([Pending].self, from: data)) ?? []
            }
            if let data = try? Data(contentsOf: folder.appendingPathComponent("library.json")) {
                works = (try? JSONDecoder().decode([Song].self, from: data)) ?? []
            }
            await refresh()
        }
        .onChange(of: jobs.map(\.id)) { _, _ in
            UserDefaults.standard.set(try? JSONEncoder().encode(jobs), forKey: jobKey)
        }
        .onChange(of: phase) { _, newPhase in
            if newPhase == .active { Task { await purgeExpiredScores(in: folder); await refresh() } }
        }
        .task(id: jobs.map(\.id)) {
            while !jobs.isEmpty && !Task.isCancelled {
                for job in jobs {
                    if statuses[job.id]?.state == "failed" { continue }
                    do {
                        let state: JobState = try await s.api.get("/jobs/" + job.id)
                        statuses[job.id] = state
                        if state.state == "complete" {
                            await refresh()
                            if works.contains(where: { $0.job_id == job.id }) { finished.insert(job.id); forget(job) }
                        } else if state.state == "cancelled" { forget(job) }
                    } catch is CancellationError { return }
                    catch let expired as SessionExpired { s.handle(expired); return }
                    catch { errors[job.id] = error.localizedDescription }
                }
                try? await Task.sleep(for: .seconds(3))
            }
        }
    }

    @State private var statuses = [String: JobState]()
    @State private var errors = [String: String]()

    func forget(_ job: Pending) {
        jobs.removeAll { $0.id == job.id }
        statuses[job.id] = nil
        errors[job.id] = nil
    }

    @ViewBuilder
    func progress(_ job: Pending) -> some View {
        let status = statuses[job.id]
        VStack(alignment: .leading, spacing: 8) {
            Text(job.title).bold()
            if let status, status.state == "failed" {
                Text(status.message ?? status.error ?? tr("실패", "Failed"))
                if status.retryable == true {
                    Button(tr("다시 시도", "Retry")) {
                        s.perform {
                            _ = try await s.api.data("/jobs/\(job.id)/retry", "POST")
                            statuses[job.id] = nil
                        }
                    }
                }
                Button(tr("목록에서 제거", "Dismiss")) { forget(job) }
            } else {
                if let status {
                    Text(status.note ?? ProgressLabels.shared.title(stage: status.stage ?? "", state: status.state))
                    if let n = status.queue_position { Text(tr("대기 순서", "Queue position") + " \(n)") }
                    if let eta = status.eta_sec { Text(ProgressLabels.shared.eta(seconds: Int32(clamping: eta))).font(.caption) }
                    ProgressView(value: Double(status.completed ?? 0), total: Double(max(1, status.total ?? 1)))
                } else if let problem = errors[job.id] {
                    Text(problem)
                    Button(tr("목록에서 제거", "Dismiss")) { forget(job) }
                } else { ProgressView() }
                Button(tr("취소", "Cancel"), role: .destructive) {
                    s.perform {
                        _ = try await s.api.data("/jobs/\(job.id)/cancel", "POST")
                        await refresh()
                    }
                }
            }
        }.buttonStyle(.borderless)
    }

    var library: some View {
        List {
            if offline { Text(tr("저장된 악보를 표시 중입니다", "Showing saved scores")) }
            Section(tr("내 악보", "My scores")) {
                ForEach(works.filter { search.isEmpty || $0.title.localizedCaseInsensitiveContains(search) }, id: \.work_id) { song in
                    NavigationLink { ScoreView(song: song, owner: user.id) } label: { SongLabel(song: song) }
                        .swipeActions {
                            Button(tr("삭제", "Delete"), role: .destructive) { removing = song }
                            Button(tr("이름 변경", "Rename")) { rename = song; newTitle = song.title }
                        }
                        .contextMenu {
                            if song.personal != true {
                                ForEach(bands, id: \.band.id) { item in
                                    Button(tr("공유", "Share") + " · " + item.band.name) {
                                        s.perform {
                                            _ = try await s.api.data("/bands/\(item.band.id)/scores", "POST", song.shareBody)
                                            await refresh()
                                        }
                                    }
                                }
                            }
                        }
                }
            }
        }
        .overlay {
            if works.isEmpty && !offline {
                ContentUnavailableView(tr("저장된 악보가 없어요", "No scores yet"), systemImage: "music.note")
            }
        }
        .navigationTitle(tr("보관함", "Library"))
        .refreshable { await refresh() }
        .searchable(text: $search)
        .confirmationDialog(tr("보관함에서 삭제할까요?", "Remove from library?"), isPresented: presented($removing), presenting: removing) { song in
            Button(tr("삭제", "Delete"), role: .destructive) {
                s.perform {
                    struct Shared: Decodable { let shared: Bool }
                    let path = "/me/works/\(song.work_id)"
                    let check: Shared = try await s.api.get(path + "/shared")
                    _ = try await s.api.data(path, "DELETE")
                    if let job = song.job_id, validJob(job), !check.shared {
                        finished.remove(job)
                        _ = try? await s.api.data("/jobs/" + job, "DELETE")
                        try? FileManager.default.removeItem(at: folder.appendingPathComponent(job))
                    }
                    await refresh()
                }
            }
        }
        .alert(tr("이름 변경", "Rename"), isPresented: presented($rename), presenting: rename) { song in
            TextField(tr("제목", "Title"), text: $newTitle)
            Button(tr("저장", "Save")) {
                s.perform {
                    _ = try await s.api.data("/me/works/\(song.work_id)", "PATCH", ["title": newTitle])
                    await refresh()
                }
            }
            Button(tr("취소", "Cancel"), role: .cancel) {}
        }
    }
}

func libraryFolder(_ id: Int) -> URL {
    URL.applicationSupportDirectory.appendingPathComponent("scores-\(id)", isDirectory: true)
}

func validJob(_ id: String) -> Bool {
    id.count == 12 && id.allSatisfy { $0.isHexDigit }
}

func presented<T>(_ item: Binding<T?>) -> Binding<Bool> {
    Binding(get: { item.wrappedValue != nil }, set: { if !$0 { item.wrappedValue = nil } })
}

struct SongLabel: View {
    let song: Song
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(song.title).font(.headline)
            Text(song.instruments.map(partName).joined(separator: " · ")).font(.subheadline)
            Text([song.date, song.shared_by_name].compactMap { $0 }.joined(separator: " · "))
                .font(.caption).foregroundStyle(.secondary)
        }.padding(.vertical, 5)
    }
}

struct CreateScore: View {
    @EnvironmentObject var s: Session
    @Binding var preset: [String]
    @State private var parts = [String]()
    @State private var personal: Bool
    let created: (Pending) -> Void
    @State private var picker = false
    @State private var title = ""
    @State private var audio: URL?
    @State private var filename = ""

    init(preset: Binding<[String]>, personal: Bool, created: @escaping (Pending) -> Void) {
        self._preset = preset
        self._personal = State(initialValue: personal)
        self.created = created
    }

    var body: some View {
        Form {
            Section {
                Text(tr("어떤 곡이든,\n우리 밴드 악보로.", "Any song,\narranged for your band.")).font(.title.bold())
                Picker("", selection: $personal) {
                    Text(tr("밴드 합주", "Band")).tag(false)
                    Text(tr("개인 연습", "Practice")).tag(true)
                }.pickerStyle(.segmented)
                Button { picker = true } label: {
                    Label(audio == nil ? tr("음원 선택", "Choose audio") : filename, systemImage: "waveform")
                }
                Text("MP3 · WAV · FLAC · OGG   /   > 30s   /   ≤ 200 MB").font(.caption).foregroundStyle(.secondary)
                TextField(tr("악보 제목", "Title"), text: $title)
                    .onChange(of: title) { _, value in
                        if value.count > 60 { title = String(value.prefix(60)) }
                    }
            }
            Section(tr("악기 선택", "Choose instruments")) {
                PartsPicker(parts: $parts, solo: personal)
                if let note = Demo.shared.guitarNote(guitars: Int32(parts.filter { $0.hasPrefix("guitar") }.count)) {
                    Text(note).font(.footnote).foregroundStyle(.secondary)
                }
            }
            Button(tr("악보 만들기", "Create score")) { upload() }
                .disabled(audio == nil || parts.isEmpty || title.trimmingCharacters(in: .whitespaces).isEmpty)
        }
        .navigationTitle(personal ? tr("개인 연습용", "Solo practice") : tr("밴드 합주용", "Band rehearsal"))
        .onDisappear {
            if let audio { try? FileManager.default.removeItem(at: audio) }
            audio = nil
        }
        .onChange(of: personal) { _, solo in if solo { parts = [] } }
        .onChange(of: preset, initial: true) { _, next in
            if !next.isEmpty { parts = next; preset = [] }
        }
        .fileImporter(isPresented: $picker, allowedContentTypes: ["mp3", "wav", "flac", "ogg"].compactMap { UTType(filenameExtension: $0) }) { result in
            s.perform {
                let source = try result.get()
                let local = try await importAudio(source)
                if let old = audio { try? FileManager.default.removeItem(at: old) }
                audio = local
                filename = source.lastPathComponent
                title = String(source.deletingPathExtension().lastPathComponent.prefix(60))
            }
        }
    }

    func upload() {
        guard let audio else { return }
        s.perform {
            let title = personal ? Demo.shared.practiceTitle(lineup: parts, title: self.title) : self.title
            let fields = ["title": title, "mode": personal ? "personal" : "band",
                          "requested": parts.filter { $0 != "guitar2" }.joined(separator: ","),
                          "lineup": parts.joined(separator: ","), "original": "",
                          "work_id": String(Int64(Date().timeIntervalSince1970 * 1000))]
            let id = try await s.api.upload(audio, fields: fields)
            created(Pending(id: id, title: title))
            try? FileManager.default.removeItem(at: audio)
            self.audio = nil
            self.title = ""
        }
    }
}

private func importAudio(_ url: URL) async throws -> URL {
    let scoped = url.startAccessingSecurityScopedResource()
    defer { if scoped { url.stopAccessingSecurityScopedResource() } }
    let ext = url.pathExtension.lowercased()
    guard ["mp3", "wav", "flac", "ogg"].contains(ext),
          let size = try url.resourceValues(forKeys: [.fileSizeKey]).fileSize,
          size > 0, size <= 200 * 1024 * 1024 else { throw RockyError("MP3, WAV, FLAC, OGG · 200 MB") }
    let target = URL.temporaryDirectory.appendingPathComponent(UUID().uuidString).appendingPathExtension(ext)
    try FileManager.default.copyItem(at: url, to: target)
    do {
        if ext != "ogg" {
            let asset = AVURLAsset(url: target)
            let duration = try await asset.load(.duration)
            let tracks = try await asset.loadTracks(withMediaType: .audio)
            guard duration.seconds > 30, !tracks.isEmpty else {
                throw RockyError(tr("30초가 넘는 음원을 선택하세요", "Choose audio longer than 30 seconds"))
            }
        }
        return target
    } catch {
        try? FileManager.default.removeItem(at: target)
        throw error
    }
}
