import XCTest
import SwiftUI
@testable import ROCKY

extension FlowTests {
    @MainActor
    func verifyFolders(api: API, user: Account, job: String) async throws {
        for (i, title) in ["여름밤의 합주", "Orange Sky", "첫눈", "Midnight Drive"].enumerated() {
            _ = try await api.data("/me/works/\(1234 + i)", "PUT", [
                "job_id": job, "title": title, "date": "2026.12.1\(i)",
                "instruments": ["piano", "bass", "guitar"], "saved_at": 100 - i
            ])
        }
        let created: [ScoreFolder] = try await api.get("/me/folders", "POST", ["name": "겨울 공연"])
        let folder = try XCTUnwrap(created.first)
        let moved: [ScoreFolder] = try await api.get("/me/folder-items", "PUT", [
            "folder_id": folder.id, "work_ids": [1234, 1235]
        ])
        XCTAssertEqual(moved.first?.work_ids, [1234, 1235])
        let index = LibraryFolders()
        await index.refresh(api, owner: user.id)
        index.active = folder.id
        XCTAssertTrue(index.includes(1234))
        XCTAssertFalse(index.includes(1236))
        index.active = 0
        XCTAssertFalse(index.includes(1234))
        XCTAssertTrue(index.includes(1236))
        try await renderLibrary(api: api, user: user)
        let removed: [ScoreFolder] = try await api.get("/me/folders/\(folder.id)", "DELETE")
        XCTAssertTrue(removed.isEmpty)
        let works: [Song] = try await api.get("/me/works")
        XCTAssertEqual(works.count, 4)
    }

    @MainActor
    private func renderLibrary(api: API, user: Account) async throws {
        let defaults = UserDefaults.standard
        let keys = ["library-guide-seen", "introSeen", "english"]
        let old = keys.map { defaults.object(forKey: $0) }
        defer { for (key, value) in zip(keys, old) { defaults.set(value, forKey: key) } }
        defaults.set(true, forKey: keys[0])
        defaults.set(true, forKey: keys[1])
        defaults.set(false, forKey: keys[2])
        let session = Session()
        session.api = api
        session.user = user
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let previous = scene.windows.first { $0.isKeyWindow }
        let window = UIWindow(windowScene: scene)
        let root = Home(user: user, initialTab: 2).environmentObject(session)
            .environment(\.locale, Locale(identifier: "ko_KR")).tint(Color(red: 1, green: 0.42, blue: 0.17))
        window.rootViewController = UIHostingController(rootView: root)
        window.overrideUserInterfaceStyle = .dark
        window.makeKeyAndVisible()
        defer { window.isHidden = true; previous?.makeKeyAndVisible() }
        // Mount the SwiftUI tree before waiting for Home.refresh to save the fixture.
        window.layoutIfNeeded()
        let file = libraryFolder(user.id).appendingPathComponent("library.json")
        var count = 0
        for _ in 0..<100 {
            if let data = try? Data(contentsOf: file),
               let scores = try? JSONDecoder().decode([Song].self, from: data) {
                count = scores.count
                if count == 4 { break }
            }
            try await Task.sleep(for: .milliseconds(100))
            window.layoutIfNeeded()
        }
        XCTAssertEqual(count, 4)
        try await Task.sleep(for: .milliseconds(750))
        window.layoutIfNeeded()
        let image = UIGraphicsImageRenderer(bounds: window.bounds).image { _ in
            window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
        let url = URL.temporaryDirectory.appendingPathComponent("rocky-preview-ios-library.png")
        try XCTUnwrap(image.pngData()).write(to: url)
    }
}
