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

struct JobState: Decodable, Equatable {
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
    @State private var transfers = [Transfer]()
    @State private var sending = [UUID: Task<Void, Never>]()
    @State private var libraryGuide = false
    @AppStorage("library-guide-seen") private var seenLibraryGuide = false
    @State private var ready: Pending?
    @State private var jobs = [Pending]()
    @State private var tab = 0
    @State private var creating = false
    @State private var solo = false
    @State private var finished = Set<String>()
    @State private var preset = [String]()
    @State private var search = ""
    @State private var removing: Song?
    @State private var sharing: Song?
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
            guard !Task.isCancelled else { return }
            offline = true
            if error is SessionExpired { s.handle(error) }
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
                    CreateScore(preset: $preset, personal: solo) { transfer in
                        transfers.insert(transfer, at: 0)
                        tab = 1
                        creating = false
                        send(transfer)
                    }
                }
            }.tag(0).tabItem { Label(tr("홈", "Home"), systemImage: "house") }
            NavigationStack {
                List {
                    ForEach(transfers) { item in sendingRow(item) }
                    ForEach(jobs) { progress($0).padding(.vertical, 8) }
                        .listRowBackground(Deck().padding(.vertical, 4)).listRowSeparator(.hidden)
                    ForEach(works.filter { finished.contains($0.job_id ?? "") }, id: \.work_id) { song in
                        NavigationLink { ScoreView(song: song, owner: user.id) } label: { SongLabel(song: song) }
                    }
                }
                .overlay {
                    if jobs.isEmpty && transfers.isEmpty && finished.isEmpty {
                        ContentUnavailableView(tr("진행 중인 곡이 없어요", "No jobs in progress"), systemImage: "waveform")
                    }
                }
                .rockyBackdrop()
                .navigationTitle(tr("진행 상태", "Progress"))
            }.tag(1).tabItem { Label(tr("진행 상태", "Progress"), systemImage: "waveform") }.badge(jobs.count + transfers.count)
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
        .overlay(alignment: .top) {
            if let ready {
                Button { tab = 2; self.ready = nil } label: {
                    Label(tr("악보 완성 · ", "Score ready · ") + ready.title, systemImage: "checkmark.circle.fill")
                        .lineLimit(2).padding().background(.regularMaterial, in: RoundedRectangle(cornerRadius: 16))
                }.padding().task(id: ready.id) {
                    try? await Task.sleep(for: .seconds(4))
                    if !Task.isCancelled { self.ready = nil }
                }
            }
        }
        .onDisappear {
            for task in sending.values { task.cancel() }
            for item in transfers { try? FileManager.default.removeItem(at: item.source) }
        }
        .task {
            if let data = UserDefaults.standard.data(forKey: jobKey) {
                jobs = (try? JSONDecoder().decode([Pending].self, from: data)) ?? []
            }
            if let data = try? Data(contentsOf: folder.appendingPathComponent("library.json")) {
                works = (try? JSONDecoder().decode([Song].self, from: data)) ?? []
            }
            await purgeExpiredScores(in: folder)
            await refresh()
        }
        .task(id: s.english) { await JobAlerts.registerIfAllowed() }
        .onChange(of: jobs.map(\.id)) { _, _ in
            if !jobs.isEmpty { JobAlerts.schedule() }
            UserDefaults.standard.set(try? JSONEncoder().encode(jobs), forKey: jobKey)
        }
        .onChange(of: phase) { _, newPhase in
            if newPhase == .background && !jobs.isEmpty { JobAlerts.schedule() }
            if newPhase == .active { Task { await JobAlerts.registerIfAllowed(); await purgeExpiredScores(in: folder); await refresh() } }
        }
        .task(id: jobs.map(\.id)) {
            while !jobs.isEmpty && !Task.isCancelled {
                for job in jobs {
                    if statuses[job.id]?.state == "failed" { continue }
                    do {
                        let state: JobState = try await s.api.get("/jobs/" + job.id)
                        try Task.checkCancellation()
                        errors[job.id] = nil
                        statuses[job.id] = state
                        if state.state == "complete" {
                            await refresh()
                            if !Task.isCancelled, works.contains(where: { $0.job_id == job.id }) {
                                finished.insert(job.id)
                                let notified = await JobAlerts.announce(job, owner: user.id)
                                if !notified && phase == .active { ready = job }
                                forget(job)
                            }
                        } else if state.state == "cancelled" { forget(job) }
                    } catch is CancellationError { return }
                    catch let expired as SessionExpired { s.handle(expired); return }
                    catch { errors[job.id] = displayError(error) }
                }
                try? await Task.sleep(for: .seconds(3))
            }
        }
    }

    @MainActor
    private func send(_ item: Transfer) {
        guard sending[item.id] == nil else { return }
        let api = s.api
        if let i = transfers.firstIndex(where: { $0.id == item.id }) { transfers[i].failure = nil }
        Task { await JobAlerts.authorize() }
        sending[item.id] = Task {
            defer { sending[item.id] = nil }
            do {
                let id = try await api.upload(item.source, fields: item.fields)
                guard !Task.isCancelled, api.token == s.api.token else {
                    _ = try? await api.data("/jobs/" + id + "/cancel", "POST")
                    return
                }
                jobs.insert(Pending(id: id, title: item.title), at: 0)
                removeTransfer(item)
            } catch {
                guard !Task.isCancelled else { return }
                if error is SessionExpired { s.handle(error); return }
                if let i = transfers.firstIndex(where: { $0.id == item.id }) {
                    transfers[i].failure = displayError(error)
                }
            }
        }
    }

    private func removeTransfer(_ item: Transfer) {
        transfers.removeAll { $0.id == item.id }
        try? FileManager.default.removeItem(at: item.source)
    }

    private func sendingRow(_ item: Transfer) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(item.title).bold()
            if let failure = item.failure {
                Text(failure)
                Button(tr("다시 시도", "Retry")) { send(item) }
            } else {
                HStack {
                    ProgressView()
                    Text(tr("음원 올리는 중", "Uploading audio"))
                }
            }
            Button(tr("취소", "Cancel"), role: .destructive) {
                sending[item.id]?.cancel()
                removeTransfer(item)
            }
        }.buttonStyle(.borderless)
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
                    JobMeter(status: status)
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

    @ViewBuilder private func actions(_ song: Song) -> some View {
        Button(role: .destructive) { removing = song } label: { Label(tr("삭제", "Delete"), systemImage: "trash") }
        Button { sharing = song } label: { Label(tr("공유", "Share"), systemImage: "person.3") }
            .disabled(song.personal == true).tint(rockyOrange)
        Button { rename = song; newTitle = song.title } label: { Label(tr("이름 변경", "Rename"), systemImage: "pencil") }
            .tint(.gray)
    }

    var library: some View {
        List {
            if offline { Text(tr("저장된 악보를 표시 중입니다", "Showing saved scores")) }
            Section(tr("내 악보", "My scores")) {
                ForEach(works.filter { search.isEmpty || $0.title.localizedCaseInsensitiveContains(search) }, id: \.work_id) { song in
                    HStack {
                        NavigationLink { ScoreView(song: song, owner: user.id) } label: { SongLabel(song: song) }
                        Menu { actions(song) } label: {
                            Image(systemName: "ellipsis").frame(width: 40, height: 44)
                        }.buttonStyle(.borderless).accessibilityLabel(tr("더보기", "More"))
                    }
                    .swipeActions(edge: .trailing, allowsFullSwipe: false) { actions(song) }
                    .listRowBackground(Deck().padding(.vertical, 5)).listRowSeparator(.hidden)
                }
            }
        }
        .rockyBackdrop()
        .confirmationDialog(bands.isEmpty ? tr("참여 중인 밴드가 없어요", "Join a band first") : tr("밴드에 공유", "Share with band"),
                            isPresented: presented($sharing), titleVisibility: .visible, presenting: sharing) { song in
            ForEach(bands, id: \.band.id) { item in
                Button(item.band.name) {
                    s.perform {
                        _ = try await s.api.data("/bands/\(item.band.id)/scores", "POST", song.shareBody)
                        await refresh()
                    }
                }
            }
            Button(tr("취소", "Cancel"), role: .cancel) {}
        }
        .overlay {
            if works.isEmpty && !offline {
                ContentUnavailableView(tr("저장된 악보가 없어요", "No scores yet"), systemImage: "music.note")
            }
        }
        .navigationTitle(tr("보관함", "Library"))
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button { libraryGuide = true } label: { Image(systemName: "questionmark.circle") }
                    .accessibilityLabel(tr("사용법 보기", "How to use"))
            }
        }
        .onAppear {
            if !seenLibraryGuide { seenLibraryGuide = true; libraryGuide = true }
        }
        .sheet(isPresented: $libraryGuide) { UsageGuide(library: true) }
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
    @State private var choosingAudio = false
    let personal: Bool
    let created: (Transfer) -> Void
    @State private var picker = false
    @State private var title = ""
    @State private var audio: URL?
    @State private var filename = ""

    init(preset: Binding<[String]>, personal: Bool, created: @escaping (Transfer) -> Void) {
        self._preset = preset
        self.personal = personal
        self.created = created
    }

    var body: some View {
        VStack {
            if choosingAudio {
                Form {
                    Section {
                        Text(tr("곡을 골라주세요", "Choose a song")).font(.title.bold())
                        Text(parts.map(partName).joined(separator: " · ")).foregroundStyle(.secondary)
                        Button { picker = true } label: {
                            Label(audio == nil ? tr("음원 선택", "Choose audio") : filename, systemImage: "waveform")
                                .frame(maxWidth: .infinity, minHeight: 110)
                                .overlay(RoundedRectangle(cornerRadius: 16).strokeBorder(rockyOrange, style: StrokeStyle(dash: [5])))
                        }
                        Text("MP3 · WAV · FLAC · OGG   /   > 30s   /   ≤ 200 MB").font(.caption).foregroundStyle(.secondary)
                        TextField(tr("악보 제목", "Title"), text: $title)
                            .onChange(of: title) { _, value in title = String(value.prefix(60)) }
                        Text(tr("밴드 악기가 없는 곡은 정확도가 낮을 수 있어요.", "Songs without band instruments may give poor results.")).font(.footnote)
                    }
                }.rockyBackdrop()
                Button(tr("악보 만들기", "Create score")) { upload() }
                    .buttonStyle(ActionKey()).padding(.horizontal)
                    .disabled(audio == nil || parts.isEmpty || title.trimmingCharacters(in: .whitespaces).isEmpty)
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        if personal { PracticeGrid(parts: $parts) }
                        else {
                            Text(tr("우리 밴드에 어떤 악기가 있나요?", "What instruments are in your band?")).font(.title2.bold())
                            BandStage(parts: $parts)
                        }
                        if let note = Demo.shared.guitarNote(guitars: Int32(parts.filter { $0.hasPrefix("guitar") }.count)) {
                            Text(note).font(.footnote).padding(12)
                                .background(rockyOrange.opacity(0.10), in: RoundedRectangle(cornerRadius: 14))
                        }
                    }.padding(20)
                }
                Button(parts.isEmpty ? tr("악기를 골라 주세요", "Pick an instrument") : tr("다음", "Next")) { choosingAudio = true }
                    .buttonStyle(ActionKey()).disabled(parts.isEmpty).padding(.horizontal)
            }
        }
        .padding(.bottom, 12).rockyBackdrop()
        .navigationTitle(choosingAudio ? tr("2 / 2단계", "Step 2 of 2") : tr("1 / 2단계", "Step 1 of 2"))
        .navigationBarTitleDisplayMode(.inline).navigationBarBackButtonHidden(choosingAudio)
        .toolbar {
            if choosingAudio {
                ToolbarItem(placement: .topBarLeading) {
                    Button { choosingAudio = false } label: { Label(tr("뒤로", "Back"), systemImage: "chevron.left") }
                }
            }
        }
        .onDisappear {
            if let audio { try? FileManager.default.removeItem(at: audio) }
            audio = nil
        }
        .onAppear {
            if personal && parts.isEmpty, let first = instruments.first(where: { s.user?.instruments.contains($0) == true }) {
                parts = [first == "guitar2" ? "guitar" : first]
            }
        }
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
        self.audio = nil
        let title = personal ? Demo.shared.practiceTitle(lineup: parts, title: self.title) : self.title
        let fields = ["title": title, "mode": personal ? "personal" : "band",
                      "requested": parts.filter { $0 != "guitar2" }.joined(separator: ","),
                      "lineup": parts.joined(separator: ","), "original": "",
                      "work_id": String(Int64(Date().timeIntervalSince1970 * 1000))]
        created(Transfer(source: audio, fields: fields))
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
