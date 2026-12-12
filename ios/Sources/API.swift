import Foundation
import RockyKit
import Security

struct RockyError: LocalizedError {
    let message: String
    var errorDescription: String? { message }
    init(_ message: String) { self.message = message }
}

enum Vault {
    static func query(_ name: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: "com.team3.rocky",
         kSecAttrAccount as String: name]
    }

    static func read(_ name: String) -> String {
        var q = query(name)
        q[kSecReturnData as String] = true
        var value: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary, &value) == errSecSuccess,
              let bytes = value as? Data else { return "" }
        return String(decoding: bytes, as: UTF8.self)
    }

    static func save(_ name: String, _ text: String) throws {
        var q = query(name)
        if text.isEmpty {
            let status = SecItemDelete(q as CFDictionary)
            guard status == errSecSuccess || status == errSecItemNotFound else { throw RockyError("Keychain \(status)") }
            return
        }
        let values = [kSecValueData as String: Data(text.utf8),
                      kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlockedThisDeviceOnly] as [String: Any]
        let status = SecItemUpdate(q as CFDictionary, values as CFDictionary)
        if status == errSecItemNotFound {
            q.merge(values) { _, new in new }
            guard SecItemAdd(q as CFDictionary, nil) == errSecSuccess else { throw RockyError("Keychain") }
        } else if status != errSecSuccess { throw RockyError("Keychain \(status)") }
    }
}

private final class NoRedirect: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

func displayError(_ error: Error) -> String {
    if let known = error as? RockyError, known.message.count < 180,
       !known.message.contains("Domain="), !known.message.contains("Exception") { return known.message }
    if error is DecodingError { return tr("서버 응답을 읽을 수 없어요.", "Could not read the server response.") }
    return tr("연결을 확인한 뒤 다시 시도해 주세요.", "Check your connection and try again.")
}

struct API {
    static var host: String {
        #if DEBUG && targetEnvironment(simulator)
        if ProcessInfo.processInfo.environment["ROCKY_LOCAL_TEST"] == "1" { return "http://localhost:8000" }
        #endif
        return "https://team3.swpp-2026-b.snu.ac.kr"
    }
    static let session = URLSession(configuration: .ephemeral, delegate: NoRedirect(), delegateQueue: nil)
    // Session tokens are private to a user. The build key is shared by this app version.
    static let buildKey: String = {
        guard let url = Bundle.main.url(forResource: "RockyAPIKey", withExtension: "txt"),
              let value = try? String(contentsOf: url, encoding: .utf8) else { return "" }
        #if DEBUG && targetEnvironment(simulator)
        // Never send a real key to a local test server, or a test key to production.
        if host == "http://localhost:8000" { return value == "rocky-local-fixture" ? value : "" }
        if value == "rocky-local-fixture" { return "" }
        #endif
        return value
    }()
    private var key: String { Self.buildKey }
    let token: String

    func data(_ path: String, _ method: String = "GET", _ body: [String: Any]? = nil) async throws -> Data {
        let client = RockyClient(baseUrl: Self.host, key: key, token: token.isEmpty ? nil : token)
        let payload = try body.map { String(decoding: try JSONSerialization.data(withJSONObject: $0), as: UTF8.self) }
        // Use a fresh connection for verification codes. Never replay a POST with an unknown outcome.
        if path == "/auth/email-code" {
            var req = try request(path, method)
            req.httpBody = payload.map { Data($0.utf8) }
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.timeoutInterval = 30
            let session = URLSession(configuration: .ephemeral, delegate: NoRedirect(), delegateQueue: nil)
            defer { session.finishTasksAndInvalidate() }
            do {
                let (bytes, result) = try await session.data(for: req)
                try check((result as? HTTPURLResponse)?.statusCode ?? 0, bytes)
                return bytes
            } catch is URLError {
                throw RockyError(tr("발송 여부를 확인하지 못했어요. 메일을 확인한 뒤 받지 못했다면 다시 요청해 주세요.",
                                    "Delivery could not be confirmed. Check your email before requesting another code."))
            }
        }
        let response: Response
        do {
            response = try await client.json(verb: method, path: path, body: payload)
        } catch {
            try Task.checkCancellation()
            guard method == "GET" else { throw error }
            try await Task.sleep(for: .milliseconds(600))
            let (data, result) = try await Self.session.data(for: request(path, method))
            try check((result as? HTTPURLResponse)?.statusCode ?? 0, data)
            return data
        }
        try Task.checkCancellation()
        let bytes = Data(response.text.utf8)
        try check(Int(response.code), bytes)
        return bytes
    }

    func check(_ status: Int, _ bytes: Data) throws {
        guard !(200...299).contains(status) else { return }
        let object = try? JSONSerialization.jsonObject(with: bytes) as? [String: Any]
        let message = object?["detail"] as? String ?? "HTTP \(status)"
        if status == 401 && message == "missing or wrong X-Rocky-Key" {
            throw RockyError(tr("앱을 최신 버전으로 업데이트해 주세요.", "Please update to the latest version of the app."))
        }
        if status == 401 && message == "login required" && !token.isEmpty {
            throw SessionExpired(token: token)
        }
        throw RockyError(message)
    }

    func get<T: Decodable>(_ path: String, _ method: String = "GET", _ body: [String: Any]? = nil) async throws -> T {
        try JSONDecoder().decode(T.self, from: await data(path, method, body))
    }

    func request(_ path: String, _ method: String) throws -> URLRequest {
        guard let url = URL(string: Self.host + path), url.host == URL(string: Self.host)?.host,
              path.hasPrefix("/") else { throw URLError(.badURL) }
        var request = URLRequest(url: url, timeoutInterval: 180)
        request.httpMethod = method
        if !key.isEmpty { request.setValue(key, forHTTPHeaderField: "X-Rocky-Key") }
        if !token.isEmpty { request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization") }
        return request
    }

    func upload(_ source: URL, fields: [String: String]) async throws -> String {
        let boundary = UUID().uuidString
        var req = try request("/jobs", "POST")
        req.setValue("multipart/form-data; boundary=" + boundary, forHTTPHeaderField: "Content-Type")
        let file = FileManager.default.temporaryDirectory.appendingPathComponent(boundary)
        defer { try? FileManager.default.removeItem(at: file) }
        try Data().write(to: file)
        let out = try FileHandle(forWritingTo: file)
        let input = try FileHandle(forReadingFrom: source)
        defer { try? input.close(); try? out.close() }
        func line(_ s: String) throws { try out.write(contentsOf: Data((s + "\r\n").utf8)) }
        for (name, value) in fields {
            try line("--\(boundary)\r\nContent-Disposition: form-data; name=\"\(name)\"\r\n\r\n\(value)")
        }
        try line("--\(boundary)\r\nContent-Disposition: form-data; name=\"file\"; filename=\"song.\(source.pathExtension)\"\r\nContent-Type: application/octet-stream\r\n")
        while let chunk = try input.read(upToCount: 65536), !chunk.isEmpty {
            try Task.checkCancellation()
            try out.write(contentsOf: chunk)
        }
        try line("\r\n--\(boundary)--")
        try out.synchronize()
        let (bytes, response) = try await Self.session.upload(for: req, fromFile: file)
        try check((response as? HTTPURLResponse)?.statusCode ?? 0, bytes)
        struct Created: Decodable { let id: String }
        return try JSONDecoder().decode(Created.self, from: bytes).id
    }

    func download(_ path: String, to target: URL) async throws {
        let (tmp, response) = try await Self.session.download(for: request(path, "GET"))
        try check((response as? HTTPURLResponse)?.statusCode ?? 0, Data())
        try Task.checkCancellation()
        try FileManager.default.createDirectory(at: target.deletingLastPathComponent(), withIntermediateDirectories: true)
        if !FileManager.default.fileExists(atPath: target.path) {
            try FileManager.default.moveItem(at: tmp, to: target)
        }
    }
}

struct SessionExpired: Error { let token: String }
