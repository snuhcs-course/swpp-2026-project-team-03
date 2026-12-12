import SwiftUI
import PDFKit
import AVFoundation
import RockyKit

struct Part: Decodable {
    let pdf: String
    let midi, mp3, measures: String?
}

struct Manifest: Decodable {
    let full_band: Part
    let instruments: [String: Part]
    let guitars_delivered: Int?
    let audio_expires_at: Double?
    let generated_parts, faint_parts: [String]?
}

private struct Positions: Decodable {
    let version: Int
    let unit: String
    let pages: [[Double]]
    let measures: [[[Double]]]

    func box(_ index: Int, in document: PDFDocument) -> (PDFPage, CGRect)? {
        guard version == 1, unit == "pt", measures.indices.contains(index),
              let b = measures[index].first, b.count == 5, b[0] >= 0, b[0] < Double(pages.count),
              let page = document.page(at: Int(b[0])) else { return nil }
        let size = pages[Int(b[0])]
        guard size.count == 2, size[0] > 0, size[1] > 0 else { return nil }
        let bounds = page.bounds(for: .mediaBox)
        let x = bounds.width / size[0], y = bounds.height / size[1]
        return (page, CGRect(x: bounds.minX + b[1] * x, y: bounds.maxY - (b[2] + b[4]) * y,
                             width: b[3] * x, height: b[4] * y))
    }
}

@MainActor
private final class Playback: ObservableObject {
    @Published var playing = false
    @Published var time = 0.0
    @Published var duration = 0.0
    @Published var clock: MeasureClock?
    var audio: AVAudioPlayer?
    var midi: AVMIDIPlayer?
    var index: Int { Int(clock?.measureAt(ms: Int64(time * 1000)) ?? 0) }

    func reset() {
        audio?.stop()
        midi?.stop()
        audio = nil
        midi = nil
        clock = nil
        playing = false
        duration = 0
        time = 0
    }

    func prepare(_ mp3: URL?, _ notes: URL?, allowed: Bool) {
        if let notes, let bytes = try? Data(contentsOf: notes) {
            clock = MeasureClock.companion.fromBase64(data: bytes.base64EncodedString())
        }
        guard allowed else { return }
        if let mp3 { audio = try? AVAudioPlayer(contentsOf: mp3) }
        if audio == nil, let notes { midi = try? AVMIDIPlayer(contentsOf: notes, soundBankURL: nil) }
        duration = audio?.duration ?? midi?.duration ?? 0
    }

    func toggle() throws {
        if playing {
            audio?.pause()
            midi?.stop()
            playing = false
        } else {
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(.playback)
            try session.setActive(true)
            if time >= duration { seek(0) }
            if let audio { playing = audio.play() }
            else if let midi { midi.currentPosition = time; midi.play(nil); playing = true }
        }
    }

    func seek(_ seconds: Double) {
        time = min(duration, max(0, seconds))
        audio?.currentTime = time
        midi?.currentPosition = time
    }

    func update() {
        guard playing else { return }
        time = audio?.currentTime ?? midi?.currentPosition ?? 0
        if !(audio?.isPlaying ?? midi?.isPlaying ?? false) { playing = false }
    }
}

// Draw one page at a time. The app owns gestures, so PDF text selection,
// copy, drag and the system PDF share menu are never exposed.
private final class PageCanvas: UIView {
    var page: PDFPage?
    var mark: CGRect?
    var transformToView: CGAffineTransform {
        guard let box = page?.bounds(for: .mediaBox), box.width > 0, box.height > 0 else { return .identity }
        let scale = min(bounds.width / box.width, bounds.height / box.height)
        return CGAffineTransform(translationX: bounds.midX, y: bounds.midY)
            .scaledBy(x: scale, y: -scale).translatedBy(x: -box.midX, y: -box.midY)
    }
    override func draw(_ rect: CGRect) {
        guard let page, let ctx = UIGraphicsGetCurrentContext() else { return }
        ctx.saveGState()
        ctx.concatenate(transformToView)
        ctx.setFillColor(UIColor.white.cgColor)
        ctx.fill(page.bounds(for: .mediaBox))
        page.draw(with: .mediaBox, to: ctx)
        if let mark {
            ctx.setFillColor(UIColor.systemOrange.withAlphaComponent(0.22).cgColor)
            ctx.fill(mark)
        }
        ctx.restoreGState()
    }
}

private struct SheetMusic: UIViewRepresentable {
    let document: PDFDocument
    let pageNumber: Int
    let positions: Positions?
    let measure: Int
    let seek: (Int) -> Void

    final class Coordinator: NSObject, UIScrollViewDelegate {
        var parent: SheetMusic
        let canvas = PageCanvas()
        init(_ parent: SheetMusic) { self.parent = parent }
        func viewForZooming(in scrollView: UIScrollView) -> UIView? { canvas }

        @objc func tapped(_ gesture: UITapGestureRecognizer) {
            guard let positions = parent.positions, let page = canvas.page else { return }
            let p = gesture.location(in: canvas).applying(canvas.transformToView.inverted())
            for index in positions.measures.indices {
                if let (candidate, rect) = positions.box(index, in: parent.document),
                   candidate === page, rect.contains(p) {
                    parent.seek(index)
                    return
                }
            }
        }
    }

    func makeCoordinator() -> Coordinator { Coordinator(self) }
    func makeUIView(context: Context) -> UIScrollView {
        let view = UIScrollView()
        let c = context.coordinator
        view.delegate = c
        view.maximumZoomScale = 4
        view.contentInsetAdjustmentBehavior = .never
        c.canvas.contentMode = .redraw
        c.canvas.backgroundColor = .clear
        view.addSubview(c.canvas)
        let layout = view.contentLayoutGuide
        let canvas = c.canvas
        canvas.translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([
            canvas.leadingAnchor.constraint(equalTo: layout.leadingAnchor),
            canvas.trailingAnchor.constraint(equalTo: layout.trailingAnchor),
            canvas.topAnchor.constraint(equalTo: layout.topAnchor),
            canvas.bottomAnchor.constraint(equalTo: layout.bottomAnchor),
            canvas.widthAnchor.constraint(equalTo: view.frameLayoutGuide.widthAnchor),
            canvas.heightAnchor.constraint(equalTo: view.frameLayoutGuide.heightAnchor)
        ])
        canvas.addGestureRecognizer(UITapGestureRecognizer(target: c, action: #selector(Coordinator.tapped(_:))))
        return view
    }
    func updateUIView(_ view: UIScrollView, context: Context) {
        let c = context.coordinator
        c.parent = self
        let page = document.page(at: pageNumber)
        let box = positions?.box(measure, in: document)
        let mark = box?.0 === page ? box?.1 : nil
        guard c.canvas.page !== page || c.canvas.mark != mark else { return }
        if c.canvas.page !== page { view.zoomScale = 1 }
        c.canvas.page = page
        c.canvas.mark = mark
        c.canvas.setNeedsDisplay()
    }
}

func scoreKeys(_ keys: [String], delivered: Int?) -> [String] {
    let pair = keys.contains("guitar_1") && keys.contains("guitar_2") && delivered != 1
    let single = keys.contains("guitar") ? "guitar" : "guitar_1"
    return keys.filter { key in
        if !["guitar", "guitar_1", "guitar_2"].contains(key) { return true }
        if pair { return key != "guitar" }
        return key == single || (key == "guitar_2" && !keys.contains(single))
    }.sorted()
}

struct ScoreView: View {
    @EnvironmentObject var s: Session
    let song: Song
    let owner: Int
    @State private var manifest: Manifest?
    @State private var document: PDFDocument?
    @State private var positions: Positions?
    @State private var page = 0
    @State private var full = false
    @State private var pageEntry = ""
    @State private var picking = false
    @State private var dragStart: Int?
    @State private var guide = false
    @AppStorage("score-guide-seen") private var seenGuide = false
    @AppStorage("english") private var english = false
    @State private var part = "band"
    @State private var shift = 0
    @State private var stars = 0
    @State private var submitted = false
    private var ratingKey: String { "rated-\(owner)-\(song.job_id ?? "")" }
    private var canRate: Bool { song.job_id != nil && !submitted && !UserDefaults.standard.bool(forKey: ratingKey) }
    @State private var comment = ""
    @State private var rating = false
    @State private var failure: String?
    @State private var attempt = 0
    @State private var follow = true
    @State private var expires = Date.distantPast
    @StateObject private var playback = Playback()

    private var choices: [String] {
        let keys = manifest?.instruments.keys.sorted() ?? []
        return ["band"] + scoreKeys(keys, delivered: manifest?.guitars_delivered)
    }

    private func label(_ key: String) -> String {
        let name = key == "guitar_1" && !choices.contains("guitar_2") ? partName("guitar") : partName(key)
        let generated = manifest?.generated_parts?.contains(key) == true
        let faint = manifest?.faint_parts?.contains(key) == true
        return name + (generated ? " ✨" : "") + (faint ? " ⚠️" : "")
    }

    private func partKey(_ key: String) -> some View {
        let on = part == key
        return Button { part = key } label: {
            HStack(spacing: 4) {
                if key != "band" {
                    InstrumentMark(part: key.hasPrefix("guitar") ? "guitar" : key, size: 16)
                }
                Text(label(key)).font(.caption.bold()).lineLimit(1).minimumScaleFactor(0.7)
            }.foregroundStyle(on ? Color.black : .primary)
                .frame(maxWidth: .infinity, minHeight: 34)
                .background(Deck(lit: on, radius: 9, inset: !on))
        }.buttonStyle(KeyPress()).accessibilityAddTraits(on ? .isSelected : [])
    }

    private var partGrid: some View {
        let keys = choices.filter { $0 != "band" }
        return VStack(spacing: 5) {
            if song.personal != true || part == "band" { partKey("band") }
            ForEach(Array(stride(from: 0, to: keys.count, by: 3)), id: \.self) { start in
                HStack(spacing: 5) {
                    ForEach(keys.dropFirst(start).prefix(3), id: \.self) { partKey($0) }
                }
            }
        }.padding(.horizontal)
    }

    var body: some View {
        VStack(spacing: 8) {
            if !full { HStack {
                Spacer()
                Picker(tr("키", "Key"), selection: $shift) {
                    ForEach(-12...12, id: \.self) { Text($0 == 0 ? tr("원키", "Original") : String(format: "%+d", $0)).tag($0) }
                }
                Menu {
                    Button(tr("사용법 보기", "How to use")) { guide = true }
                    if canRate { Button(tr("평가하기", "Rate")) { rating = true } }
                    Toggle(tr("악보 따라가기", "Follow score"), isOn: $follow)
                } label: { Image(systemName: "ellipsis.circle").font(.title2) }
            }.padding(.horizontal)
                partGrid
            }
            if let document {
                pages(document)
            } else if let failure {
                ContentUnavailableView {
                    Label(tr("악보를 열지 못했어요", "Cannot open score"), systemImage: "music.note")
                } description: { Text(failure) } actions: {
                    Button(tr("다시 시도", "Retry")) { attempt += 1 }
                }
            } else { ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity) }
            if playback.duration > 0 {
                HStack {
                    Button {
                        do { try playback.toggle() } catch { s.handle(error) }
                    } label: { Image(systemName: playback.playing ? "pause.fill" : "play.fill")
                        .foregroundStyle(.black).frame(width: 44, height: 44).background(Deck(lit: true, radius: 24))
                    }.buttonStyle(KeyPress())
                    Slider(value: Binding(get: { playback.time }, set: playback.seek), in: 0...playback.duration)
                    Text(String(format: "%d:%02d", Int(playback.time) / 60, Int(playback.time) % 60))
                        .monospacedDigit()
                }.padding(10).background(Deck()).padding(.horizontal)
            } else if document != nil && expires <= Date() {
                Text(tr("음원 재생 기간이 끝났어요", "Audio has expired")).font(.footnote)
            }
        }
        .navigationTitle(song.title).navigationBarTitleDisplayMode(.inline)
        .toolbar(full ? .hidden : .visible, for: .navigationBar, .tabBar)
        .statusBarHidden(full)
        .sheet(isPresented: $guide) { UsageGuide(library: false) }
        .onAppear { if !seenGuide { seenGuide = true; guide = true } }
        .onChange(of: playback.index) { _, _ in followMeasure() }
        .onChange(of: playback.playing) { _, playing in if playing { followMeasure() } }
        .onChange(of: follow) { _, enabled in if enabled { followMeasure() } }
        .alert(tr("페이지 이동", "Go to page"), isPresented: $picking) {
            TextField("1–\(document?.pageCount ?? 1)", text: $pageEntry).keyboardType(.numberPad)
            Button(tr("이동", "Go")) { if let n = Int(pageEntry) { page = n - 1 } }
                .disabled(!(1...max(1, document?.pageCount ?? 1)).contains(Int(pageEntry) ?? 0))
            Button(tr("취소", "Cancel"), role: .cancel) {}
        }
        .task(id: "\(part)-\(shift)-\(attempt)") {
            do { try await load() }
            catch {
                if !Task.isCancelled {
                    failure = displayError(error)
                    if error is SessionExpired { s.handle(error) }
                }
            }
        }
        .task {
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(150))
                if playback.duration > 0 && Date() >= expires { playback.reset() }
                playback.update()
            }
        }
        .onDisappear { playback.reset() }
        .sheet(isPresented: $rating) { ratingCard.presentationDetents([.medium, .large]) }
    }

    private var ratingCard: some View {
        ScrollView {
            VStack(spacing: 20) {
                Text(tr("이 악보는 어땠나요?", "How was this score?")).font(.title3.bold())
                Text(tr("별점은 더 좋은 악보를 만드는 데 도움이 돼요.", "Your rating helps improve future scores."))
                    .font(.footnote).foregroundStyle(.secondary)
                HStack(spacing: 0) {
                    ForEach(1...5, id: \.self) { n in
                        Button { stars = n } label: {
                            Image(systemName: "star.fill").font(.title)
                                .foregroundStyle(n <= stars ? rockyOrange : Color.gray.opacity(0.4))
                                .frame(maxWidth: .infinity, minHeight: 44)
                        }.accessibilityLabel(tr("\(n)점", "\(n) out of 5"))
                            .accessibilityAddTraits(stars == n ? .isSelected : [])
                    }
                }
                TextField(tr("한 줄 의견 (선택)", "Feedback (optional)"), text: $comment).textFieldStyle(.roundedBorder)
                Button(tr("제출", "Submit")) {
                    guard let id = song.job_id else { return }
                    s.perform {
                        _ = try await s.api.data("/jobs/\(id)/rating", "PUT",
                            ["stars": stars, "comment": comment, "title": song.title, "instruments": song.instruments])
                        page = min(page, max(0, (document?.pageCount ?? 1) - 1))
                        UserDefaults.standard.set(true, forKey: ratingKey)
                        submitted = true
                        rating = false
                    }
                }.buttonStyle(ActionKey()).disabled(stars == 0 || s.busy)
            }.multilineTextAlignment(.center).padding(20).background(Deck()).padding()
        }
    }

    private func followMeasure() {
        guard follow, let document, page < document.pageCount, let (target, _) = positions?.box(playback.index, in: document) else { return }
        let next = document.index(for: target)
        if next != page && next < document.pageCount { page = next }
    }

    private func pages(_ score: PDFDocument) -> some View {
        VStack(spacing: 0) {
            TabView(selection: $page) {
                ForEach(0..<score.pageCount, id: \.self) { i in
                    SheetMusic(document: score, pageNumber: i, positions: positions, measure: playback.index) { index in
                        if let ms = playback.clock?.seekPositionMs(measure: Int32(index)) {
                            playback.seek(ms.doubleValue / 1000)
                        }
                    }.tag(i)
                }
                if canRate { ratingCard.tag(score.pageCount) }
            }.tabViewStyle(.page(indexDisplayMode: .never))
            HStack {
                Button { guide = true } label: { Image(systemName: "questionmark.circle").frame(width: 44, height: 44) }
                    .accessibilityLabel(tr("사용법 보기", "How to use"))
                Spacer()
                Text(page == score.pageCount ? tr("★ 별점", "★ Rate") : "\(page + 1) / \(score.pageCount)").monospacedDigit().font(.headline)
                    .frame(minWidth: 92, minHeight: 36).background(Deck(radius: 22)).contentShape(Rectangle())
                    .onTapGesture { pageEntry = ""; picking = true }
                    .gesture(DragGesture(minimumDistance: 8).onChanged { value in
                        if dragStart == nil { dragStart = page }
                        page = min(score.pageCount - 1, max(0, (dragStart ?? page) + Int(value.translation.width / 15)))
                    }.onEnded { _ in dragStart = nil })
                    .accessibilityAddTraits(.isButton)
                    .accessibilityHint(tr("눌러서 페이지 이동", "Tap to enter a page number"))
                Spacer()
                Button { full.toggle() } label: {
                    Image(systemName: full ? "arrow.down.right.and.arrow.up.left" : "arrow.up.left.and.arrow.down.right")
                        .frame(width: 44, height: 44)
                }.accessibilityLabel(full ? tr("전체 화면 종료", "Exit full screen") : tr("전체 화면", "Full screen"))
            }.padding(.horizontal)
        }
    }

    private func load() async throws {
        playback.reset()
        failure = nil
        document = nil
        positions = nil
        page = 0
        guard let job = song.job_id, validJob(job) else { throw RockyError(tr("작업 번호가 없어요", "No job ID")) }
        let route = "/jobs/" + job + (shift == 0 ? "" : "/transpositions/\(shift)")
        let folder = libraryFolder(owner).appendingPathComponent(job).appendingPathComponent(String(shift))
        let metadata = folder.appendingPathComponent("result.json")
        let data: Data
        if let cached = try? Data(contentsOf: metadata) {
            data = cached
        } else {
            data = try await fetchManifest(route, transposed: shift != 0)
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try data.write(to: metadata, options: .atomic)
        }
        let result = try JSONDecoder().decode(Manifest.self, from: data)
        try Task.checkCancellation()
        manifest = result
        if part != "band" && !choices.contains(part) { part = "band"; return }
        if song.personal == true && part == "band" && attempt == 0, let first = song.instruments.first {
            let key = first == "guitar" && choices.contains("guitar_1") ? "guitar_1" : first
            if result.instruments[key] != nil { attempt = 1; part = key; return }
        }
        guard let entry = part == "band" ? result.full_band : result.instruments[part] else { part = "band"; return }
        let saved = (try? metadata.resourceValues(forKeys: [.creationDateKey]).creationDate) ?? Date()
        expires = result.audio_expires_at.map { Date(timeIntervalSince1970: $0) } ?? saved.addingTimeInterval(86400)
        if expires <= Date() { purgeAudio(in: folder) }

        func file(_ relative: String?) async throws -> URL? {
            guard let relative else { return nil }
            guard !relative.contains(".."), !relative.hasPrefix("/"), !relative.contains("%"),
                  !relative.contains("?"), !relative.contains("#") else { throw URLError(.badURL) }
            let local = folder.appendingPathComponent(relative)
            if !FileManager.default.fileExists(atPath: local.path) {
                try await s.api.download(route + "/files/" + relative, to: local)
            }
            return local
        }

        guard let url = try await file(entry.pdf), let score = PDFDocument(url: url), score.pageCount > 0 else { throw RockyError("PDF") }
        try Task.checkCancellation()
        document = score
        let notes = try? await file(entry.midi ?? result.full_band.midi)
        let boxes = try? await file(entry.measures)
        let mp3 = expires > Date() ? try? await file(entry.mp3) : nil
        try Task.checkCancellation()
        if let boxes { positions = try? JSONDecoder().decode(Positions.self, from: Data(contentsOf: boxes)) }
        playback.prepare(mp3, entry.midi == nil ? nil : notes, allowed: expires > Date())
        if entry.midi == nil, let notes, let bytes = try? Data(contentsOf: notes) {
            playback.clock = MeasureClock.companion.fromBase64(data: bytes.base64EncodedString())
        }
    }

    private func fetchManifest(_ path: String, transposed: Bool) async throws -> Data {
        if !transposed { return try await s.api.data(path + "/result") }
        var data = try await s.api.data(path, "POST")
        for _ in 0..<400 {
            let json = try JSONSerialization.jsonObject(with: data) as? [String: Any]
            if json?["full_band"] != nil { return data }
            if json?["state"] as? String == "failed" { throw RockyError(json?["error"] as? String ?? "Transpose") }
            try await Task.sleep(for: .milliseconds(1500))
            data = try await s.api.data(path)
        }
        throw URLError(.timedOut)
    }
}

func purgeAudio(in folder: URL) {
    let fm = FileManager.default
    guard let entries = fm.enumerator(at: folder, includingPropertiesForKeys: nil) else { return }
    for case let file as URL in entries where file.pathExtension.lowercased() == "mp3" {
        try? fm.removeItem(at: file)
    }
}

func purgeExpiredScores(in folder: URL) async {
    await Task.detached(priority: .utility) { removeExpiredAudio(in: folder) }.value
}

private func removeExpiredAudio(in folder: URL) {
    guard let files = FileManager.default.enumerator(at: folder, includingPropertiesForKeys: [.creationDateKey]) else { return }
    for case let url as URL in files where url.lastPathComponent == "result.json" {
        guard let data = try? Data(contentsOf: url),
              let manifest = try? JSONDecoder().decode(Manifest.self, from: data) else { continue }
        let created = (try? url.resourceValues(forKeys: [.creationDateKey]).creationDate) ?? Date()
        let until = manifest.audio_expires_at.map { Date(timeIntervalSince1970: $0) } ?? created.addingTimeInterval(86400)
        if until <= Date() { purgeAudio(in: url.deletingLastPathComponent()) }
    }
}
