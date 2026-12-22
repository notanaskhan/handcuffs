// Design mockups only. Menu bar, cursor scene, step panel, caption.
import SwiftUI

struct MenuBarStrip: View {
    let t: Theme
    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 14) {
                Spacer()
                ForEach(CharState.allCases, id: \.self) { s in
                    CharacterView(dir: t.dir, state: s, size: 18, ink: t.menuInk, cut: t.menuBar, badge: t.accent)
                }
                Image(systemName: "wifi").font(.system(size: 13, weight: .medium)).foregroundStyle(t.menuInk)
                Text("Tue 22 Dec  9:41").font(t.ui(13, .medium)).foregroundStyle(t.menuInk)
            }
            .padding(.horizontal, 14).frame(height: 26).background(t.menuBar)
            .overlay(alignment: .bottom) { Rectangle().fill(t.hairline).frame(height: 1) }
            HStack(alignment: .top, spacing: 0) {
                ForEach(CharState.allCases, id: \.self) { s in
                    VStack(spacing: 8) {
                        CharacterView(dir: t.dir, state: s, size: 52, ink: t.text, cut: t.backdrop, badge: t.accent)
                        Text(s.rawValue).font(t.ui(11, .medium)).foregroundStyle(t.text2)
                    }.frame(maxWidth: .infinity)
                }
            }
            Text("Menu bar: template glyph in system ink, 18 pt. The only colour ever shown there is the needs-you badge.")
                .font(t.ui(11)).foregroundStyle(t.text3).padding(.horizontal, 14)
        }
    }
}

/// A neutral browser window with a video-site search field, the agent cursor and the target highlight.
struct CursorScene: View {
    let t: Theme
    var chrome: Color { t.dark ? hex(0x202124) : hex(0xFFFFFF) }
    var bar: Color { t.dark ? hex(0x35363A) : hex(0xEEF0F3) }
    var page: Color { t.dark ? hex(0x0F0F0F) : hex(0xFFFFFF) }
    var ptext: Color { t.dark ? hex(0xE8EAED) : hex(0x202124) }
    var body: some View {
        ZStack(alignment: .topLeading) {
            VStack(spacing: 0) {
                HStack(spacing: 7) {
                    ForEach(0..<3) { _ in Circle().fill(ptext.opacity(0.22)).frame(width: 11, height: 11) }
                    RoundedRectangle(cornerRadius: 14).fill(bar).frame(height: 26)
                        .overlay(alignment: .leading) { Text("youtube.com").font(.system(size: 12)).foregroundStyle(ptext.opacity(0.7)).padding(.leading, 14) }
                        .padding(.leading, 12)
                }.padding(.horizontal, 12).frame(height: 44).background(chrome)
                ZStack(alignment: .topLeading) {
                    page
                    HStack(spacing: 0) {
                        Text("lo-fi beats").font(.system(size: 15)).foregroundStyle(ptext.opacity(0.85)).padding(.leading, 16)
                        Spacer()
                        Rectangle().fill(ptext.opacity(0.12)).frame(width: 1)
                        Image(systemName: "magnifyingglass").font(.system(size: 15)).foregroundStyle(ptext).frame(width: 56)
                    }
                    .frame(width: 380, height: 38)
                    .background(Capsule().strokeBorder(ptext.opacity(0.25), lineWidth: 1))
                    .overlay { highlight.padding(t.dir == .graphite ? -4 : -7) }
                    .offset(x: 70, y: 44)
                    VStack(alignment: .leading, spacing: 10) {
                        ForEach(0..<2) { i in
                            HStack(spacing: 12) {
                                RoundedRectangle(cornerRadius: 8).fill(ptext.opacity(0.08)).frame(width: 150, height: 84)
                                VStack(alignment: .leading, spacing: 6) {
                                    RoundedRectangle(cornerRadius: 3).fill(ptext.opacity(0.12)).frame(width: 200, height: 10)
                                    RoundedRectangle(cornerRadius: 3).fill(ptext.opacity(0.08)).frame(width: 120 + CGFloat(i) * 30, height: 8)
                                }
                            }
                        }
                    }.offset(x: 70, y: 112)
                    glidePath
                    cursor.offset(x: 70 + 300 - 2, y: 44 + 19 - 2)
                }
            }
            .frame(width: 560, height: 330)
            .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).strokeBorder(t.hairline, lineWidth: 1))
            .shadow(color: .black.opacity(0.18), radius: 16, y: 6)
        }
    }

    @ViewBuilder var highlight: some View {
        if t.dir == .graphite {
            Capsule().fill(t.accentSoft).overlay(Capsule().strokeBorder(t.accent, lineWidth: 2))
        } else {
            CornerBrackets().stroke(t.accent, style: StrokeStyle(lineWidth: 2.5, lineCap: .round, lineJoin: .round))
        }
    }

    var glidePath: some View {
        Path { p in
            p.move(to: CGPoint(x: 520, y: 270))
            p.addQuadCurve(to: CGPoint(x: 372, y: 66), control: CGPoint(x: 500, y: 120))
        }
        .stroke(t.accent.opacity(0.55), style: StrokeStyle(lineWidth: 1.5, lineCap: .round, dash: [2, 6]))
    }

    var cursor: some View {
        CharacterView(dir: t.dir, state: .acting, size: 34, ink: t.accent, cut: t.onAccent, badge: t.accent, outline: .white)
            .shadow(color: .black.opacity(0.25), radius: 3, y: 1)
    }
}

/// Ink's highlight: four corner marks around the target, like registration marks on a proof.
struct CornerBrackets: Shape {
    func path(in r: CGRect) -> Path {
        let l: CGFloat = 11
        var p = Path()
        p.move(to: CGPoint(x: r.minX, y: r.minY + l)); p.addLine(to: CGPoint(x: r.minX, y: r.minY)); p.addLine(to: CGPoint(x: r.minX + l, y: r.minY))
        p.move(to: CGPoint(x: r.maxX - l, y: r.minY)); p.addLine(to: CGPoint(x: r.maxX, y: r.minY)); p.addLine(to: CGPoint(x: r.maxX, y: r.minY + l))
        p.move(to: CGPoint(x: r.maxX, y: r.maxY - l)); p.addLine(to: CGPoint(x: r.maxX, y: r.maxY)); p.addLine(to: CGPoint(x: r.maxX - l, y: r.maxY))
        p.move(to: CGPoint(x: r.minX + l, y: r.maxY)); p.addLine(to: CGPoint(x: r.minX, y: r.maxY)); p.addLine(to: CGPoint(x: r.minX, y: r.maxY - l))
        return p
    }
}

struct StepPanel: View {
    let t: Theme
    let steps: [(String, Int)] = [("Opening Chrome", 2), ("Searching YouTube", 2), ("Playing \u{201C}lofi hip hop radio\u{201D}", 1)]
    var body: some View {
        Panel(t: t, width: 320) {
            VStack(alignment: .leading, spacing: 0) {
                HStack(spacing: 8) {
                    CharacterView(dir: t.dir, state: .acting, size: 18, ink: t.text, cut: t.surface, badge: t.accent)
                    Text("Atlas").font(t.ui(13, .semibold)).foregroundStyle(t.text)
                    Spacer()
                    HStack(spacing: 4) { Keycap(t: t, k: "esc"); Keycap(t: t, k: "esc") }
                    Text("Stop").font(t.ui(12, .medium)).foregroundStyle(t.text)
                        .padding(.horizontal, 9).frame(height: 22)
                        .background(RoundedRectangle(cornerRadius: t.controlRadius - 1).fill(t.raised))
                        .overlay(RoundedRectangle(cornerRadius: t.controlRadius - 1).strokeBorder(t.hairline))
                }
                Text("Play lo-fi music on YouTube").font(t.voice(t.dir == .ink ? 16 : 14, .medium)).foregroundStyle(t.text)
                    .padding(.top, 10).padding(.bottom, 10)
                if t.dir == .graphite { graphiteSteps } else { inkSteps }
            }.padding(14)
        }
    }
    var graphiteSteps: some View {
        VStack(alignment: .leading, spacing: 7) {
            ForEach(steps, id: \.0) { s in
                HStack(spacing: 8) {
                    if s.1 == 2 {
                        Image(systemName: "checkmark").font(.system(size: 10, weight: .bold)).foregroundStyle(t.text3).frame(width: 14)
                    } else {
                        Circle().trim(from: 0, to: 0.7).stroke(t.accent, style: StrokeStyle(lineWidth: 2, lineCap: .round))
                            .frame(width: 11, height: 11).frame(width: 14)
                    }
                    Text(s.0 + (s.1 == 1 ? "\u{2026}" : "")).font(t.ui(13, s.1 == 1 ? .medium : .regular))
                        .foregroundStyle(s.1 == 1 ? t.text : t.text2)
                }
            }
        }
    }
    var inkSteps: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(Array(steps.enumerated()), id: \.offset) { i, s in
                HStack(alignment: .top, spacing: 10) {
                    VStack(spacing: 0) {
                        Text("\(i + 1)").font(t.ui(10, .bold)).foregroundStyle(s.1 == 1 ? t.onAccent : t.text2)
                            .frame(width: 18, height: 18)
                            .background(Circle().fill(s.1 == 1 ? t.accent : t.raised))
                            .overlay(Circle().strokeBorder(s.1 == 1 ? .clear : t.hairline))
                        if i < steps.count - 1 { Rectangle().fill(t.hairline).frame(width: 1, height: 10) }
                    }
                    Text(s.0 + (s.1 == 1 ? "\u{2026}" : "")).font(t.ui(13, s.1 == 1 ? .semibold : .regular))
                        .foregroundStyle(s.1 == 1 ? t.text : t.text2).padding(.top, 1)
                }
            }
        }
    }
}

struct CaptionView: View {
    let t: Theme
    var body: some View {
        if t.dir == .graphite {
            Panel(t: t, width: 320) {
                HStack(spacing: 10) {
                    HStack(spacing: 2) {
                        ForEach([5, 11, 16, 9, 13, 6, 10], id: \.self) { h in
                            Capsule().fill(t.accent).frame(width: 3, height: CGFloat(h))
                        }
                    }.frame(width: 34)
                    (Text("play some lo-fi music on yo").foregroundStyle(t.text) + Text("u").foregroundStyle(t.text3))
                        .font(t.ui(14)).lineLimit(1).truncationMode(.head)
                    Spacer(minLength: 0)
                    HStack(spacing: 3) { Keycap(t: t, k: "\u{2303}"); Keycap(t: t, k: "\u{2325}"); Keycap(t: t, k: "V") }
                }.padding(.horizontal, 12).frame(height: 44)
            }
        } else {
            Panel(t: t, width: 320) {
                HStack(spacing: 0) {
                    Rectangle().fill(t.accent).frame(width: 3)
                    VStack(alignment: .leading, spacing: 6) {
                        HStack(spacing: 0) {
                            Text("play some lo-fi music on you").font(t.voice(17)).foregroundStyle(t.text)
                            Rectangle().fill(t.accent).frame(width: 1.5, height: 18).padding(.leading, 1)
                        }
                        Text("Listening. Let go of \u{2303}\u{2325}V to send.").font(t.ui(11)).foregroundStyle(t.text3)
                    }.padding(.horizontal, 12).padding(.vertical, 10)
                }.fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}
