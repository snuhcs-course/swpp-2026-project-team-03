import SwiftUI
import PhotosUI

struct BandInfo: Decodable, Identifiable {
    let id: Int
    let name, invite_code: String
    let owner_id: Int
}
struct Summary: Decodable {
    let band: BandInfo
    let member_count, score_count: Int
}
struct Member: Decodable {
    let user_id: Int
    let nickname: String
    let instruments: [String]
    let is_owner: Bool
}
struct Detail: Decodable {
    let band: BandInfo
    let members: [Member]
    let scores: [Song]
}

struct Bands: View {
    @EnvironmentObject var s: Session
    let bands: [Summary]
    let works: [Song]
    let refresh: () async -> Void
    let create: ([String]) -> Void
    @State private var joining = false
    @State private var input = ""
    @State private var parts = [String]()

    var body: some View {
        List {
            ForEach(bands, id: \.band.id) { summary in
                NavigationLink {
                    BandPage(id: summary.band.id, works: works, refresh: refresh, create: create)
                } label: {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(summary.band.name).font(.headline)
                        Text("♟ \(summary.member_count)  ·  ♫ \(summary.score_count)").foregroundStyle(.secondary)
                    }
                }
            }
            Section {
                Picker("", selection: $joining) {
                    Text(tr("새 밴드", "Create")).tag(false)
                    Text(tr("초대 코드로 참여", "Join by code")).tag(true)
                }.pickerStyle(.segmented).onChange(of: joining) { _, _ in input = "" }
                TextField(joining ? tr("초대 코드", "Invite code") : tr("밴드 이름", "Band name"), text: $input)
                PartsPicker(parts: $parts, choices: ["piano", "drums", "bass", "guitar", "vocal"])
                Button(joining ? tr("참여", "Join") : tr("밴드 만들기", "Create band")) {
                    s.perform {
                        let value = input.trimmingCharacters(in: .whitespaces)
                        let body: [String: Any] = [(joining ? "code" : "name"): joining ? value.uppercased().replacingOccurrences(of: "-", with: "") : value, "instruments": parts]
                        _ = try await s.api.data(joining ? "/bands/join" : "/bands", "POST", body)
                        input = ""
                        parts = []
                        await refresh()
                    }
                }.buttonStyle(ActionKey()).listRowBackground(Color.clear).disabled(input.isEmpty || parts.isEmpty)
            }
        }.rockyBackdrop().navigationTitle(tr("내 밴드", "My bands")).refreshable { await refresh() }
    }
}

struct BandPage: View {
    @EnvironmentObject var s: Session
    @Environment(\.dismiss) var dismiss
    let id: Int
    let works: [Song]
    let refresh: () async -> Void
    let create: ([String]) -> Void
    @State private var detail: Detail?
    @State private var leaving = false
    @State private var name = ""
    @State private var renamed: Song?
    @State private var title = ""
    var path: String { "/bands/\(id)" }

    func load() async {
        do {
            let current: Detail = try await s.api.get(path)
            detail = current
            name = current.band.name
        } catch { s.handle(error) }
    }

    var body: some View {
        List {
            if let d = detail {
                Section {
                    ShareLink(item: d.band.invite_code) {
                        Label(d.band.invite_code, systemImage: "square.and.arrow.up")
                    }
                    if s.user?.id == d.band.owner_id {
                        TextField(tr("밴드 이름", "Band name"), text: $name)
                        Button(tr("이름 저장", "Save name")) {
                            s.perform {
                                _ = try await s.api.data(path, "PATCH", ["name": name])
                                await load()
                                await refresh()
                            }
                        }.disabled(name == d.band.name)
                    }
                }
                Section(tr("멤버", "Members")) {
                    ForEach(d.members, id: \.user_id) { member in
                        LabeledContent((member.is_owner ? "★ " : "") + member.nickname,
                                       value: member.instruments.map(partName).joined(separator: " · "))
                    }
                    Button(tr("이 밴드로 악보 만들기", "Create for this band")) {
                        let all = d.members.flatMap(\.instruments)
                        var lineup = instruments.filter { all.contains($0) }
                        if all.filter({ $0 == "guitar" }).count > 1 { lineup.append("guitar2") }
                        create(lineup)
                    }.buttonStyle(ActionKey()).listRowBackground(Color.clear)
                }
                Section(tr("공유 악보", "Shared scores")) {
                    ForEach(d.scores) { song in
                        NavigationLink { ScoreView(song: song, owner: s.user?.id ?? 0) } label: { SongLabel(song: song) }
                            .swipeActions {
                                Button(tr("이름 변경", "Rename")) { renamed = song; title = song.title }
                            }
                    }
                    Menu(tr("보관함에서 공유", "Share from library")) {
                        ForEach(works.filter { $0.personal != true }, id: \.work_id) { song in
                            Button(song.title) {
                                s.perform {
                                    _ = try await s.api.data(path + "/scores", "POST", song.shareBody)
                                    await load()
                                    await refresh()
                                }
                            }
                        }
                    }
                }
                Button(tr("밴드 나가기", "Leave band"), role: .destructive) { leaving = true }
            } else { ProgressView() }
        }
        .rockyBackdrop().navigationTitle(detail?.band.name ?? "ROCKY")
        .task { await load() }
        .refreshable { await load() }
        .alert(tr("제목 수정", "Rename score"), isPresented: presented($renamed), presenting: renamed) { song in
            TextField(tr("제목", "Title"), text: $title)
            Button(tr("저장", "Save")) {
                guard let score = song.id else { return }
                s.perform {
                    _ = try await s.api.data(path + "/scores/\(score)", "PATCH", ["title": title])
                    await load()
                }
            }
            Button(tr("취소", "Cancel"), role: .cancel) {}
        }
        .confirmationDialog(tr("밴드에서 나갈까요?", "Leave this band?"), isPresented: $leaving) {
            Button(tr("나가기", "Leave"), role: .destructive) {
                s.perform {
                    _ = try await s.api.data(path + "/leave", "POST", [:])
                    dismiss()
                    await refresh()
                }
            }
        }
    }
}

struct Profile: View {
    @EnvironmentObject var s: Session
    let user: Account
    @State private var nickname = ""
    @State private var report = ""
    @State private var steps = ""
    @State private var password = ""
    @State private var parts = [String]()
    @State private var deleting = false
    @State private var photo: PhotosPickerItem?
    @State private var image: UIImage?

    var body: some View {
        Form {
            Section(user.email) {
                if let image {
                    Image(uiImage: image).resizable().scaledToFill().frame(width: 88, height: 88).clipShape(Circle())
                }
                PhotosPicker(tr("사진 변경", "Change photo"), selection: $photo, matching: .images)
                    .onChange(of: photo) { _, item in
                        guard let item else { return }
                        s.perform {
                            guard let bytes = try await item.loadTransferable(type: Data.self),
                                  let source = UIImage(data: bytes),
                                  let preview = await source.byPreparingThumbnail(ofSize: CGSize(width: 640, height: 640)),
                                  let jpg = preview.jpegData(compressionQuality: 0.86) else { throw RockyError("JPEG") }
                            var request = try s.api.request("/me/photo", "PUT")
                            request.setValue("image/jpeg", forHTTPHeaderField: "Content-Type")
                            let (data, response) = try await API.session.upload(for: request, from: jpg)
                            try s.api.check((response as? HTTPURLResponse)?.statusCode ?? 0, data)
                            image = preview
                        }
                    }
                if image != nil {
                    Button(tr("사진 삭제", "Delete photo"), role: .destructive) {
                        s.perform { _ = try await s.api.data("/me/photo", "DELETE"); image = nil }
                    }
                }
                TextField(tr("닉네임", "Nickname"), text: $nickname)
                PartsPicker(parts: $parts, choices: ["piano", "drums", "bass", "guitar", "vocal"])
                Toggle(tr("다크 모드", "Dark mode"), isOn: $s.dark)
                Toggle("English", isOn: $s.english)
                Button(tr("저장", "Save")) {
                    s.perform {
                        let updated: Account = try await s.api.get("/me", "PATCH", ["nickname": nickname, "instruments": parts])
                        s.user = updated
                        _ = try await s.api.data("/me/settings", "PUT", ["dark": s.dark, "lang": s.english ? "en" : "ko"])
                    }
                }
            }
            Section(tr("오류 신고", "Report a bug")) {
                TextField(tr("문제 설명", "What happened?"), text: $report, axis: .vertical)
                TextField(tr("재현 방법", "Steps"), text: $steps, axis: .vertical)
                Button(tr("보내기", "Send")) {
                    s.perform {
                        _ = try await s.api.data("/bug-reports", "POST", ["what": report, "steps": steps, "os": "iOS", "screen": "profile"])
                        report = ""; steps = ""
                    }
                }.disabled(report.isEmpty)
            }
            Button(tr("로그아웃", "Sign out")) {
                s.perform { _ = try? await s.api.data("/auth/logout", "POST", [:]); s.clear() }
            }
            Button(tr("회원 탈퇴", "Delete account"), role: .destructive) { deleting = true }
        }.rockyBackdrop().navigationTitle(tr("내 정보", "Profile"))
        .task {
            nickname = user.nickname
            parts = user.instruments
            if let request = try? s.api.request("/users/\(user.id)/photo", "GET"),
               let (data, _) = try? await API.session.data(for: request) { image = UIImage(data: data) }
        }
        .alert(tr("계정을 영구 삭제할까요?", "Permanently delete your account?"), isPresented: $deleting) {
            SecureField(tr("비밀번호", "Password"), text: $password)
            Button(tr("탈퇴", "Delete"), role: .destructive) {
                s.perform {
                    defer { password = "" }
                    _ = try await s.api.data("/me/delete", "POST", ["password": password])
                    try? FileManager.default.removeItem(at: libraryFolder(user.id))
                    UserDefaults.standard.removeObject(forKey: "jobs-\(user.id)")
                    s.clear()
                }
            }
            Button(tr("취소", "Cancel"), role: .cancel) { password = "" }
        }
    }
}
