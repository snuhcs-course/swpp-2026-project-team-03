import SwiftUI

let rockyOrange = Color(red: 1, green: 0.42, blue: 0.15)

private struct PressedKey: EnvironmentKey { static let defaultValue = false }
private extension EnvironmentValues {
    var pressedSurface: Bool {
        get { self[PressedKey.self] }
        set { self[PressedKey.self] = newValue }
    }
}

struct KeyPress: ButtonStyle {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.environment(\.pressedSurface, configuration.isPressed)
            .scaleEffect(configuration.isPressed && !reduceMotion ? 0.976 : 1)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.11), value: configuration.isPressed)
    }
}

struct Deck: View {
    @Environment(\.pressedSurface) private var pressed
    @Environment(\.colorScheme) private var scheme
    var lit = false
    var radius: CGFloat = 18
    var inset = false

    var body: some View {
        let dark = scheme == .dark
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        let base = lit ? rockyOrange : (dark ? Color(white: 0.115) : .white)
        let down = pressed || inset
        let fill = inset && !lit ? Color(white: dark ? 0.04 : 0.92) : base
        shape.fill(fill.shadow(.inner(color: .black.opacity(down ? (dark ? 0.65 : 0.19) : (lit ? 0.18 : 0.06)),
                                      radius: down ? 5 : 4, y: down ? 3 : -3))
                        .shadow(.inner(color: .white.opacity(down ? 0.09 : (lit ? 0.46 : 0.11)),
                                       radius: 1, y: down ? -1 : 1.5)))
            .overlay(shape.fill(LinearGradient(colors: [.white.opacity(down ? 0 : 0.035), .clear],
                                               startPoint: .top, endPoint: .bottom)))
            .shadow(color: .black.opacity(inset ? 0 : (dark ? 0.48 : 0.13)), radius: down ? 1 : 5, y: down ? 1 : 4)
            .shadow(color: rockyOrange.opacity(lit ? (down ? 0.14 : 0.32) : 0), radius: down ? 4 : 12, y: down ? 1 : 6)
    }
}

struct ActionKey: ButtonStyle {
    @Environment(\.isEnabled) private var enabled
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.font(.headline).foregroundStyle(.black)
            .frame(maxWidth: .infinity, minHeight: 52)
            .background(Deck(lit: true, radius: 14))
            .environment(\.pressedSurface, configuration.isPressed || !enabled)
            .opacity(enabled ? 1 : 0.45)
            .scaleEffect(configuration.isPressed ? 0.98 : 1)
    }
}

extension View {
    func rockyBackdrop() -> some View {
        scrollContentBackground(.hidden)
            .background(Color(uiColor: UIColor { traits in
                traits.userInterfaceStyle == .dark ? UIColor(white: 0.055, alpha: 1) : .systemGroupedBackground
            }).ignoresSafeArea())
    }
}

struct InstrumentMark: View {
    let part: String
    var size: CGFloat = 26
    var body: some View {
        Image("stage-" + (part == "guitar2" ? "guitar" : part))
            .resizable().scaledToFit().frame(width: size, height: size).accessibilityHidden(true)
    }
}

struct PracticeGrid: View {
    @Binding var parts: [String]

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(tr("어떤 악기를 연습하나요?", "Which instrument are you practicing?")).font(.title2.bold())
            Text(tr("연습할 악기 하나를 골라 주세요. 그 악기의 악보만 만들어요.",
                    "Pick one instrument. We’ll make just its score.")).font(.subheadline).foregroundStyle(.secondary)
            LazyVGrid(columns: [GridItem(.flexible(), spacing: 12), GridItem(.flexible())], spacing: 12) {
                ForEach(instruments.dropLast(), id: \.self) { part in
                    tile(part)
                }
            }
            if !parts.contains("guitar") {
                Text(tr("원곡에 있는 악기는 밴드용보다 채보시간이 단축돼요.",
                        "Instruments in the original song can be transcribed faster than in band mode.")).font(.footnote)
            }
            Text(tr("두 종류 이상의 악보가 필요하면 밴드 합주용을 선택하세요.",
                    "For multiple instruments, use Band rehearsal.")).font(.footnote).foregroundStyle(.secondary)
        }.padding(.vertical, 8)
    }

    private func tile(_ part: String) -> some View {
        let on = parts.contains(part)
        let two = parts.contains("guitar2")
        return ZStack(alignment: .topTrailing) {
            Button { parts = on ? [] : [part] } label: {
                VStack(alignment: .leading) {
                    HStack {
                        InstrumentMark(part: part, size: 32)
                        Spacer()
                        if part == "guitar" && !on { Text(tr("1~2대", "1–2")).font(.caption) }
                    }
                    Spacer()
                    Text(partName(part)).font(.headline)
                }.padding(12).frame(maxWidth: .infinity, minHeight: 108, alignment: .leading)
                    .background(Deck(lit: on)).contentShape(Rectangle())
            }.buttonStyle(KeyPress()).accessibilityAddTraits(on ? .isSelected : [])
            if part == "guitar" && on {
                HStack(spacing: 0) {
                    Button { parts = ["guitar"] } label: { Image(systemName: "minus.circle.fill").frame(width: 32, height: 44) }.disabled(!two)
                    Text(two ? "2" : "1").bold()
                    Button { parts = ["guitar", "guitar2"] } label: { Image(systemName: "plus.circle.fill").frame(width: 32, height: 44) }.disabled(two)
                }.font(.body).padding(4)
            }
        }.foregroundStyle(on ? Color.black : .primary)
    }
}
