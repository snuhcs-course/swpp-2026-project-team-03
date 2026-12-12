import SwiftUI

struct ScoreFolder: Codable, Identifiable {
    let id: Int64
    let name: String
    let work_ids: [Int64]
}

@MainActor
final class LibraryFolders: ObservableObject {
    @Published private(set) var folders: [ScoreFolder] = []
    @Published var active: Int64? // nil = all, zero = unfiled
    private var members = [Int64: Int64]()
    private var revision = 0
    private var cache: URL?

    func includes(_ id: Int64) -> Bool {
        guard let active else { return true }
        return (members[id] ?? 0) == active
    }

    private func apply(_ list: [ScoreFolder]) {
        members.removeAll()
        for folder in list { for id in folder.work_ids { members[id] = folder.id } }
        folders = list
        if let active, active != 0, !list.contains(where: { $0.id == active }) { self.active = nil }
    }

    func refresh(_ api: API, owner: Int) async {
        let file = libraryFolder(owner).appendingPathComponent("folders.json")
        if cache != file {
            apply([])
            cache = file
            if let data = try? Data(contentsOf: file), let list = try? JSONDecoder().decode([ScoreFolder].self, from: data) {
                apply(list)
            }
        }
        let version = revision
        // An older server or offline connection must not hide the cached scores.
        guard let list: [ScoreFolder] = try? await api.get("/me/folders"),
              !Task.isCancelled, version == revision else { return }
        save(list)
    }

    private func save(_ list: [ScoreFolder]) {
        apply(list)
        if let cache {
            try? FileManager.default.createDirectory(at: cache.deletingLastPathComponent(), withIntermediateDirectories: true)
            try? JSONEncoder().encode(list).write(to: cache, options: .atomic)
        }
    }

    func change(_ session: Session, _ method: String, _ path: String, _ body: [String: Any]? = nil) {
        let api = session.api
        session.perform {
            do {
                let list: [ScoreFolder] = try await api.get(path, method, body)
                guard api.token == session.api.token else { return }
                self.revision += 1
                self.save(list)
                if method == "POST" { self.active = list.last?.id }
            } catch let error as RockyError {
                switch error.message {
                case "Folder already exists":
                    throw RockyError(tr("같은 이름의 폴더가 있어요.", "This folder name is taken."))
                case "Invalid folder name":
                    throw RockyError(tr("폴더 이름을 확인해 주세요.", "Check the folder name."))
                case "Folder not found", "Score not found":
                    throw RockyError(tr("폴더 또는 악보를 찾을 수 없어요. 보관함을 새로고침해 주세요.",
                                        "Folder or score unavailable. Refresh Library."))
                default: throw error
                }
            }
        }
    }
}

struct FolderShelf: View {
    @ObservedObject var index: LibraryFolders
    let songs: [Song]
    @EnvironmentObject private var session: Session
    @State private var editing: ScoreFolder?
    @State private var deleting: ScoreFolder?
    @State private var name = ""
    @State private var moving = false

    private var clean: String { name.trimmingCharacters(in: .whitespacesAndNewlines).precomposedStringWithCanonicalMapping }

    var body: some View {
        VStack(spacing: 12) {
            HStack {
                Text(tr("폴더", "Folders")).font(.headline)
                Spacer()
                if !index.folders.isEmpty && songs.contains(where: { index.includes($0.work_id) }) {
                    Button(tr("이동", "Move")) { moving = true }.padding(.trailing, 6)
                }
                Button {
                    name = ""
                    editing = ScoreFolder(id: 0, name: "", work_ids: [])
                } label: {
                    Label(tr("새 폴더", "New folder"), systemImage: "folder.badge.plus").font(.subheadline.bold())
                }.accessibilityIdentifier("library_new_folder")
            }.buttonStyle(.borderless)
            ScrollViewReader { reader in
                ScrollView(.horizontal) {
                    HStack(spacing: 10) {
                        chip(nil, tr("전체", "All"), songs.count)
                        let known = Set(songs.map(\.work_id))
                        chip(0, tr("미분류", "Unfiled"), known.subtracting(index.folders.flatMap(\.work_ids)).count)
                        ForEach(index.folders) { folder in
                            chip(folder.id, folder.name, known.intersection(folder.work_ids).count, folder)
                        }
                    }.padding(.vertical, 8).padding(.horizontal, 2)
                }.scrollIndicators(.hidden)
                    .onChange(of: index.active) { _, id in reader.scrollTo(id ?? -1, anchor: .center) }
            }
        }
        .listRowBackground(Color.clear).listRowInsets(EdgeInsets())
        .alert(editing?.id == 0 ? tr("새 폴더", "New folder") : tr("이름 변경", "Rename"),
               isPresented: presented($editing), presenting: editing) { folder in
            TextField(tr("폴더 이름", "Folder name"), text: $name)
            Button(tr("저장", "Save")) {
                let new = folder.id == 0
                index.change(session, new ? "POST" : "PATCH", new ? "/me/folders" : "/me/folders/\(folder.id)", ["name": clean])
            }.disabled(clean.isEmpty || clean.unicodeScalars.count > 30)
            Button(tr("취소", "Cancel"), role: .cancel) {}
        } message: { _ in Text(tr("최대 30자", "Up to 30 characters")) }
        .confirmationDialog(tr("폴더만 삭제할까요?", "Delete folder only?"), isPresented: presented($deleting),
                            titleVisibility: .visible, presenting: deleting) { folder in
            Button(tr("폴더 삭제", "Delete folder"), role: .destructive) {
                index.change(session, "DELETE", "/me/folders/\(folder.id)")
            }
        } message: { folder in
            Text(tr("‘\(folder.name)’의 악보는 미분류로 이동해요.", "Scores in ‘\(folder.name)’ will stay under Unfiled."))
        }
        .sheet(isPresented: $moving) {
            MoveScores(songs: songs.filter { index.includes($0.work_id) }, folders: index.folders) { ids, target in
                index.change(session, "PUT", "/me/folder-items", ["work_ids": Array(ids), "folder_id": target.map { $0 as Any } ?? NSNull()])
            }
        }
    }

    private func chip(_ id: Int64?, _ title: String, _ count: Int, _ folder: ScoreFolder? = nil) -> some View {
        let selected = index.active == id
        return HStack(spacing: 0) {
            Button { index.active = id } label: {
                HStack(spacing: 6) {
                    if folder != nil { Image(systemName: "folder.fill") }
                    Text(title).font(.subheadline.bold()).lineLimit(1).frame(maxWidth: 152)
                    Text(String(count)).font(.caption.monospacedDigit()).opacity(0.8)
                }.padding(.leading, 13).padding(.trailing, folder == nil ? 13 : 0).frame(minHeight: 46)
            }.accessibilityAddTraits(selected ? .isSelected : [])
            if let folder {
                Menu {
                    Button(tr("이름 변경", "Rename")) { name = folder.name; editing = folder }
                    Button(tr("폴더 삭제", "Delete folder"), role: .destructive) { deleting = folder }
                } label: { Image(systemName: "ellipsis").frame(width: 38, height: 46) }
            }
        }
        .buttonStyle(.plain).foregroundStyle(selected ? Color.black : .primary)
        .background {
            RoundedRectangle(cornerRadius: 15).fill((selected ? Color(red: 1, green: 0.42, blue: 0.16) :
                Color(uiColor: .secondarySystemGroupedBackground)).shadow(.inner(color: .white.opacity(0.15), radius: 1, y: 1)))
                .shadow(color: selected ? .orange.opacity(0.24) : .black.opacity(0.12), radius: 4, y: 3)
        }.id(id ?? -1)
    }
}

private struct MoveScores: View {
    let songs: [Song]
    let folders: [ScoreFolder]
    let move: (Set<Int64>, Int64?) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var picked: Set<Int64> = []
    @State private var choosing = false

    var body: some View {
        NavigationStack {
            List(songs, id: \.work_id) { song in
                Button {
                    if !picked.insert(song.work_id).inserted { picked.remove(song.work_id) }
                } label: {
                    HStack {
                        Image(systemName: picked.contains(song.work_id) ? "checkmark.circle.fill" : "circle")
                        SongLabel(song: song).foregroundStyle(.primary)
                    }
                }
            }
            .navigationTitle(tr("악보 선택", "Select scores"))
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button(tr("취소", "Cancel")) { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button(tr("이동", "Move")) { choosing = true }.disabled(picked.isEmpty)
                }
            }
            .confirmationDialog(tr("폴더로 이동", "Move to folder"), isPresented: $choosing) {
                Button(tr("미분류", "Unfiled")) { dismiss(); move(picked, nil) }
                ForEach(folders) { folder in
                    Button(folder.name) { dismiss(); move(picked, folder.id) }
                }
            }
        }
    }
}
