import SwiftUI

struct Welcome: View {
    let user: Account
    let start: (Bool) -> Void
    @State private var expanded = false
    @State private var intro = false
    @AppStorage("introSeen") private var seen = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                HStack {
                    Text(tr("\(user.nickname)님, 반가워요", "Hi, \(user.nickname)"))
                        .foregroundStyle(.secondary).lineLimit(1)
                    Spacer()
                    NavigationLink { Profile(user: user) } label: {
                        HStack {
                            Text(tr("내 정보", "Profile")).font(.footnote)
                            Text(String(user.nickname.prefix(1))).bold().frame(width: 36, height: 36)
                                .background(.orange.opacity(0.18), in: Circle())
                        }.padding(5).padding(.leading, 8).background(.thinMaterial, in: Capsule())
                    }
                }
                Text(tr("오늘은 어떤 곡을 연주하나요?", "What are you playing today?"))
                    .font(.system(size: 31, weight: .heavy, design: .rounded)).padding(.bottom, 8)
                mode(true)
                mode(false)
                DisclosureGroup(tr("이렇게 만들어요", "How it works"), isExpanded: $expanded) {
                    VStack(alignment: .leading, spacing: 18) {
                        ForEach(steps.indices, id: \.self) { i in
                            Label(steps[i].1, systemImage: "\(i + 1).circle.fill")
                        }
                        Button(tr("처음 안내 다시 보기", "See the intro again")) { intro = true }
                    }.frame(maxWidth: .infinity, alignment: .leading).padding(.top)
                }.padding(18).background(Deck())
            }.padding(24)
        }
        .rockyBackdrop()
        .toolbar(.hidden, for: .navigationBar)
        .onAppear { if !seen { intro = true } }
        .sheet(isPresented: $intro, onDismiss: { seen = true }) {
            VStack {
                TabView {
                    ForEach(steps.indices, id: \.self) { i in
                        VStack(spacing: 26) {
                            Image(systemName: steps[i].0).font(.system(size: 76)).foregroundStyle(.orange)
                            Text(steps[i].1).font(.title2.bold())
                            Text(steps[i].2).foregroundStyle(.secondary)
                        }.multilineTextAlignment(.center).padding(24)
                    }
                }.tabViewStyle(.page)
                Button(tr("시작하기", "Get started")) { intro = false }
                    .buttonStyle(.borderedProminent).controlSize(.large).padding()
            }.presentationDetents([.large])
        }
    }

    var steps: [(String, String, String)] {
        [("person.3.fill", tr("연습 방식과 악기 고르기", "Pick a mode and instruments"),
          tr("혼자면 내 악기, 합주면 우리 밴드 악기를 골라요.", "Choose your instrument or your band's lineup.")),
         ("waveform", tr("곡 올리기", "Upload a song"),
          tr("30초가 넘는 MP3·WAV·FLAC·OGG 파일을 올려요.", "Choose an MP3, WAV, FLAC or OGG longer than 30 seconds.")),
         ("music.note.list", tr("나만의 악보 받기", "Get your scores"),
          tr("보관함에서 파트별 악보를 열고 마디를 눌러 들어 보세요. 음원은 24시간 동안 재생할 수 있어요.",
             "Open a score in your library and tap a measure to listen. Audio is available for 24 hours."))]
    }

    func mode(_ solo: Bool) -> some View {
        Button { start(solo) } label: {
            VStack(alignment: .leading, spacing: 12) {
                HStack {
                    Image(systemName: solo ? "person" : "person.3").font(.title3.bold())
                        .frame(width: 42, height: 42).background(Circle().fill(Color.black.opacity(0.2).shadow(.inner(color: .black.opacity(0.5), radius: 4, y: 3))))
                    Spacer()
                    Image(systemName: "arrow.right").font(.headline)
                        .frame(width: 38, height: 38).background(Deck(lit: true, radius: 24))
                }
                VStack(alignment: .leading, spacing: 8) {
                    Text(solo ? tr("개인 연습용", "Solo practice") : tr("밴드 합주용", "Band rehearsal"))
                        .font(.title3.bold())
                    Text(solo ? tr("내가 연주할 악기의 악보만 받아요", "Scores just for the instruments you play")
                              : tr("우리 밴드 파트별 악보를 받아요", "A score for every part in your band"))
                        .font(.subheadline).multilineTextAlignment(.leading)
                }

            }
            .padding(20).frame(maxWidth: .infinity, minHeight: 116)
            .foregroundStyle(.black).background(Deck(lit: true, radius: 22))
        }.buttonStyle(KeyPress())
    }
}
