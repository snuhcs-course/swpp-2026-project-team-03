import SwiftUI

struct BandStage: View {
    @Binding var parts: [String]
    private let spots = ["bass", "drums", "piano", "guitar", "guitar2"]
    private let orange = Color(red: 1, green: 0.42, blue: 0.17)

    static func toggle(_ key: String, in parts: [String]) -> [String] {
        var chosen = Set(parts)
        if key == "guitar2" && !chosen.contains("guitar") { return parts }
        if chosen.remove(key) == nil { chosen.insert(key) }
        if !chosen.contains("guitar") { chosen.remove("guitar2") }
        return instruments.filter(chosen.contains)
    }

    private func name(_ key: String) -> String { partName(key == "guitar" ? "guitar_1" : key) }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            GeometryReader { geo in
                let w = geo.size.width
                ZStack(alignment: .topLeading) {
                    LinearGradient(colors: [Color(white: 0.17), Color(white: 0.045)], startPoint: .top, endPoint: .bottom)
                    Ellipse().fill(.white.opacity(0.06)).frame(width: w * 1.5, height: 200).offset(x: -w/4, y: 127)
                    Rectangle().fill(.white.opacity(0.18)).frame(height: 3).offset(y: 10)
                    ForEach(spots.indices, id: \.self) { i in
                        let x = w * [CGFloat(0.18), 0.5, 0.82, 0.31, 0.69][i]
                        let y: CGFloat = [84, 74, 84, 212, 212][i]
                        if parts.contains(spots[i]) {
                            Path { path in
                                path.move(to: CGPoint(x: x, y: 10))
                                path.addLine(to: CGPoint(x: x - 52, y: y))
                                path.addLine(to: CGPoint(x: x + 52, y: y))
                                path.closeSubpath()
                            }.fill(LinearGradient(colors: [orange.opacity(0.38), orange.opacity(0.025)], startPoint: .top, endPoint: .bottom))
                        }
                    }
                    ForEach(spots.indices, id: \.self) { i in
                        spot(spots[i], width: w)
                            .position(x: w * [CGFloat(0.18), 0.5, 0.82, 0.31, 0.69][i],
                                      y: [CGFloat(84), 74, 84, 212, 212][i])
                    }
                }.clipShape(RoundedRectangle(cornerRadius: 18))
            }.frame(height: 280)
            HStack {
                VStack(alignment: .leading) {
                    Text(tr("우리 밴드", "Your band")).font(.caption.bold()).foregroundStyle(.secondary)
                    Text(parts.isEmpty ? tr("악기를 눌러 선택하세요", "Tap an instrument") :
                            spots.filter(parts.contains).map(name).joined(separator: " · ")).font(.subheadline.bold())
                }
                Spacer()
                Text("\(parts.count)").font(.title2.bold()).foregroundStyle(orange)
            }
            if !parts.contains("guitar") {
                Text(tr("기타 1을 먼저 선택하면 기타 2를 추가할 수 있어요.", "Pick Guitar 1 to add Guitar 2."))
                    .font(.footnote).foregroundStyle(.secondary)
            }
        }
    }

    private func spot(_ key: String, width: CGFloat) -> some View {
        let on = parts.contains(key)
        let locked = key == "guitar2" && !parts.contains("guitar")
        let size = min(width * 0.26, key == "drums" ? CGFloat(76) : 64)
        return Button {
            withAnimation(.easeOut(duration: 0.18)) { parts = Self.toggle(key, in: parts) }
        } label: {
            VStack(spacing: 5) {
                Image("stage-" + (key == "guitar2" ? "guitar" : key))
                    .resizable().scaledToFit().frame(width: size * 0.52, height: size * 0.52)
                    .frame(width: size, height: size)
                    .foregroundStyle(on ? Color.black : Color.white)
                    .background(on ? orange : Color(white: 0.2), in: Circle())
                    .overlay(Circle().stroke(on ? orange : .white.opacity(0.45),
                                             style: StrokeStyle(lineWidth: 2, dash: locked ? [4,4] : [])))
                    .shadow(color: orange.opacity(on ? 0.5 : 0), radius: 10)
                    .overlay(alignment: .topTrailing) {
                        if on { Image(systemName: "checkmark.circle.fill").symbolRenderingMode(.palette).foregroundStyle(.black, .white) }
                    }
                Text(name(key)).font(.caption.bold()).foregroundStyle(on ? orange : .white).lineLimit(1).minimumScaleFactor(0.7)
            }.frame(width: width * 0.32).opacity(locked ? 0.42 : 1)
        }.buttonStyle(.plain).disabled(locked).accessibilityLabel(name(key))
            .accessibilityAddTraits(on ? .isSelected : [])
    }
}

struct UsageGuide: View {
    let library: Bool
    @Environment(\.dismiss) private var dismiss
    @State private var step = 0
    var pages: [(String, String, String)] {
        library ? [
            ("books.vertical", tr("내 악보", "My scores"), tr("완성된 악보는 보관함에 저장돼요. 곡을 눌러 열고 검색으로 찾아보세요.", "Open a finished score by tapping it, or search by title.")),
            ("hand.draw", tr("악보 관리", "Manage scores"), tr("곡을 왼쪽으로 밀면 이름을 바꾸거나 삭제할 수 있어요.", "Swipe left to rename or delete a score.")),
            ("person.3", tr("밴드에 공유", "Share with a band"), tr("합주용 곡을 길게 눌러 내 밴드를 선택하세요.", "Hold a rehearsal score to share it with one of your bands."))
        ] : [
            ("music.note.list", tr("파트 선택", "Choose a part"), tr("상단에서 밴드 전체 또는 악기별 악보를 골라요.", "Use the part menu to see and hear an instrument or the full band.")),
            ("rectangle.split.2x1", tr("페이지 이동", "Turn pages"), tr("좌우로 넘기거나 쪽 번호를 눌러 이동해요. 길게 눌러 밀어도 돼요.", "Swipe sideways, tap the page number or drag across it to jump.")),
            ("play.circle", tr("마디 재생", "Play a measure"), tr("마디를 누르면 그 위치로 이동해요. 재생 중에는 악보가 따라가요.", "Tap a measure to seek. The score follows playback.")),
            ("arrow.up.left.and.arrow.down.right", tr("키와 전체 화면", "Key and full screen"), tr("상단에서 키를 바꾸고 아래쪽 확장 버튼으로 크게 보세요.", "Change key above or use the expand button below.")),
            ("star", tr("평가하기", "Rate the score"), tr("더보기 메뉴에서 별점을 남기거나 사용법을 다시 볼 수 있어요.", "Open the menu to rate this score or replay this guide."))
        ]
    }
    var body: some View {
        VStack(spacing: 22) {
            HStack {
                Text("\(step + 1) / \(pages.count)").monospacedDigit()
                Spacer()
                Button(tr("건너뛰기", "Skip")) { dismiss() }
            }
            TabView(selection: $step) {
                ForEach(pages.indices, id: \.self) { i in
                    VStack(spacing: 20) {
                        Image(systemName: pages[i].0).font(.system(size: 52)).foregroundStyle(.orange)
                        Text(pages[i].1).font(.title2.bold())
                        Text(pages[i].2).multilineTextAlignment(.center)
                    }.padding(.bottom, 35).tag(i)
                }
            }.tabViewStyle(.page).indexViewStyle(.page(backgroundDisplayMode: .always))
            Button(step == pages.count - 1 ? tr("완료", "Done") : tr("다음", "Next")) {
                if step == pages.count - 1 { dismiss() } else { withAnimation { step += 1 } }
            }.buttonStyle(.borderedProminent)
        }.padding(24).presentationDetents([.medium, .large])
    }
}
