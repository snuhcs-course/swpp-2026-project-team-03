import XCTest
import SwiftUI
import PDFKit
import AVFoundation
@testable import ROCKY

final class FlowTests: XCTestCase {
    @MainActor
    func testInstrumentSurfaces() throws {
        for name in ["piano", "bass", "drums", "guitar", "vocal"] {
            XCTAssertNotNil(UIImage(named: "stage-" + name))
        }
        let selections = Binding.constant(["guitar", "guitar2"])
        for dark in [true, false] {
            for width: CGFloat in [320, 390] {
                let content = VStack(spacing: 24) {
                    PracticeGrid(parts: selections)
                    PartsPicker(parts: .constant(["piano", "bass"]), choices: ["piano", "drums", "bass", "guitar", "vocal"])
                    BandStage(parts: .constant(["piano", "bass", "drums"]))
                    Button("Next") {}.buttonStyle(ActionKey())
                }.padding(16).frame(width: width).background(dark ? Color(white: 0.055) : Color(white: 0.95))
                    .environment(\.colorScheme, dark ? .dark : .light)
                let renderer = ImageRenderer(content: content)
                let image = try XCTUnwrap(renderer.uiImage)
                XCTAssertEqual(image.size.width, width)
                let file = URL.temporaryDirectory.appendingPathComponent("rocky-preview-\(Int(width))-\(dark).png")
                try XCTUnwrap(image.pngData()).write(to: file)
            }
        }
    }

    @MainActor
    func testStageAndParts() {
        XCTAssertEqual(BandStage.toggle("guitar2", in: []), [])
        XCTAssertEqual(BandStage.toggle("guitar2", in: ["guitar"]), ["guitar", "guitar2"])
        XCTAssertEqual(BandStage.toggle("guitar", in: ["bass", "guitar", "guitar2"]), ["bass"])
        XCTAssertEqual(scoreKeys(["guitar", "guitar_1", "guitar_2"], delivered: nil), ["guitar_1", "guitar_2"])
        XCTAssertEqual(scoreKeys(["guitar", "guitar_1", "guitar_2"], delivered: 1), ["guitar"])
        XCTAssertEqual(scoreKeys(["guitar", "drums"], delivered: nil), ["drums", "guitar"])
    }

    func testSafeErrorsAndLanguage() {
        let defaults = UserDefaults.standard
        let old = defaults.object(forKey: "english")
        defer { defaults.set(old, forKey: "english") }
        defaults.set(true, forKey: "english")
        XCTAssertEqual(partName("piano"), "Piano")
        XCTAssertEqual(partName("vocal"), "Vocals")
        XCTAssertFalse(displayError(URLError(.secureConnectionFailed)).contains("Domain"))
        defaults.set(false, forKey: "english")
        XCTAssertEqual(partName("bass"), "베이스")
    }

    @MainActor
    func testBandScoreRoundTrip() async throws {
        guard API.host == "http://localhost:8000" else {
            XCTFail("This test requires the isolated local fixture")
            return
        }
        let suffix = String(UUID().uuidString.prefix(8))
        let anonymous = API(token: "")
        if !API.buildKey.isEmpty {
            let request = try anonymous.request("/auth/options", "GET")
            XCTAssertTrue(request.value(forHTTPHeaderField: "X-Rocky-Key") == "rocky-local-fixture")
        }
        let auth: AuthResult = try await anonymous.get("/auth/signup", "POST", [
            "email": suffix + "@example.org", "nickname": "i" + suffix, "password": "Rocky1234",
            "instruments": ["bass"], "device": "simulator"
        ])
        let api = API(token: auth.token)
        let me: Account = try await api.get("/me")
        XCTAssertEqual(me.id, auth.user.id)
        _ = try await api.data("/bands", "POST", ["name": "ROCKY", "instruments": ["bass"]])
        let bands: [Summary] = try await api.get("/bands")
        let band = try XCTUnwrap(bands.first)
        let folder = URL.temporaryDirectory.appendingPathComponent(suffix)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        let source = folder.appendingPathComponent("song.wav")
        try Data("RIFFfixture".utf8).write(to: source)
        let id = try await api.upload(source, fields: [
            "requested": "bass,guitar,drums,piano", "lineup": "bass,guitar,drums,piano",
            "original": "", "work_id": "1234", "mode": "band", "title": "테스트"
        ])
        XCTAssertTrue(validJob(id))
        for _ in 0..<60 {
            let status: JobState = try await api.get("/jobs/" + id)
            if status.state == "complete" { break }
            if status.state == "failed" { XCTFail(status.error ?? "Job failed"); return }
            try await Task.sleep(for: .seconds(1))
        }
        let manifest: Manifest = try await api.get("/jobs/\(id)/result")
        let songs: [Song] = try await api.get("/me/works")
        let song = try XCTUnwrap(songs.first)
        XCTAssertEqual(song.job_id, id)
        let route = "/bands/\(band.band.id)"
        _ = try await api.data(route + "/scores", "POST", song.shareBody)
        let detail: Detail = try await api.get(route)
        XCTAssertEqual(detail.scores.first?.job_id, id)

        let full = manifest.full_band
        let paths = [full.pdf, try XCTUnwrap(full.midi), try XCTUnwrap(full.mp3)]
        var files = [URL]()
        for path in paths {
            let local = folder.appendingPathComponent(path)
            try await api.download("/jobs/\(id)/files/" + path, to: local)
            files.append(local)
        }
        XCTAssertEqual(PDFDocument(url: files[0])?.pageCount, 1)
        XCTAssertEqual(try Data(contentsOf: files[1]).prefix(4), Data("MThd".utf8))
        XCTAssertGreaterThan(try AVAudioPlayer(contentsOf: files[2]).duration, 0)
    }
}
