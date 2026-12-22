// Design mockups only (docs/design.md). Not a shipping target; Apple frameworks only.
import SwiftUI

enum Direction: String, CaseIterable { case graphite, ink }

func hex(_ v: UInt32, _ a: Double = 1) -> Color {
    Color(.sRGB, red: Double((v >> 16) & 0xff) / 255, green: Double((v >> 8) & 0xff) / 255,
          blue: Double(v & 0xff) / 255, opacity: a)
}

struct Theme {
    let dir: Direction
    let dark: Bool
    let name: String
    let backdrop, surface, raised, hairline, text, text2, text3: Color
    let accent, onAccent, danger, success, menuBar, menuInk: Color
    let panelRadius, controlRadius: CGFloat
    let shadowOpacity, shadowRadius, shadowY: CGFloat

    var accentSoft: Color { accent.opacity(dark ? 0.20 : 0.12) }

    /// Title font: Graphite stays in SF Pro; Ink sets its "voice" lines (task, caption, titles) in New York.
    func voice(_ size: CGFloat, _ weight: Font.Weight = .regular) -> Font {
        dir == .ink ? .system(size: size, weight: weight, design: .serif) : .system(size: size, weight: weight)
    }
    func ui(_ size: CGFloat, _ weight: Font.Weight = .regular) -> Font { .system(size: size, weight: weight) }

    static func make(_ dir: Direction, dark: Bool) -> Theme {
        switch (dir, dark) {
        case (.graphite, false):
            return Theme(dir: dir, dark: dark, name: "Graphite",
                backdrop: hex(0xE4E5E8), surface: hex(0xFFFFFF), raised: hex(0xF4F4F6), hairline: hex(0x000000, 0.10),
                text: hex(0x1C1C1E), text2: hex(0x5B5B60), text3: hex(0x8A8A8F),
                accent: hex(0xC4470A), onAccent: hex(0xFFFFFF), danger: hex(0xC4161C), success: hex(0x1F7A36),
                menuBar: hex(0xF2F2F3), menuInk: hex(0x1C1C1E),
                panelRadius: 12, controlRadius: 7, shadowOpacity: 0.16, shadowRadius: 18, shadowY: 8)
        case (.graphite, true):
            return Theme(dir: dir, dark: dark, name: "Graphite",
                backdrop: hex(0x18191B), surface: hex(0x2A2A2D), raised: hex(0x343437), hairline: hex(0xFFFFFF, 0.12),
                text: hex(0xF2F2F4), text2: hex(0xA6A6AB), text3: hex(0x76767B),
                accent: hex(0xFF8A3D), onAccent: hex(0x1F0F04), danger: hex(0xFF5A4F), success: hex(0x3DD263),
                menuBar: hex(0x2B2B2E), menuInk: hex(0xF2F2F4),
                panelRadius: 12, controlRadius: 7, shadowOpacity: 0.45, shadowRadius: 18, shadowY: 8)
        case (.ink, false):
            return Theme(dir: dir, dark: dark, name: "Ink",
                backdrop: hex(0xE6E2D8), surface: hex(0xFBFAF6), raised: hex(0xF1EEE6), hairline: hex(0x1B1A17, 0.14),
                text: hex(0x1B1A17), text2: hex(0x5A564E), text3: hex(0x8C877D),
                accent: hex(0x17694A), onAccent: hex(0xFFFFFF), danger: hex(0xB3261E), success: hex(0x17694A),
                menuBar: hex(0xF0EDE6), menuInk: hex(0x1B1A17),
                panelRadius: 8, controlRadius: 6, shadowOpacity: 0.10, shadowRadius: 24, shadowY: 10)
        case (.ink, true):
            return Theme(dir: dir, dark: dark, name: "Ink",
                backdrop: hex(0x121210), surface: hex(0x1F1E1B), raised: hex(0x2A2926), hairline: hex(0xF4F1EA, 0.13),
                text: hex(0xF4F1EA), text2: hex(0xB5B0A5), text3: hex(0x7C786F),
                accent: hex(0x4CC38A), onAccent: hex(0x0B2117), danger: hex(0xFF6B5E), success: hex(0x4CC38A),
                menuBar: hex(0x262522), menuInk: hex(0xF4F1EA),
                panelRadius: 8, controlRadius: 6, shadowOpacity: 0.50, shadowRadius: 24, shadowY: 10)
        }
    }
}

/// Opaque panel: solid surface, hairline border, one soft shadow. Never translucent.
struct Panel<Content: View>: View {
    let t: Theme
    var width: CGFloat? = nil
    @ViewBuilder var content: Content
    var body: some View {
        content
            .frame(width: width, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: t.panelRadius, style: .continuous).fill(t.surface))
            .overlay(RoundedRectangle(cornerRadius: t.panelRadius, style: .continuous).strokeBorder(t.hairline, lineWidth: 1))
            .shadow(color: .black.opacity(t.shadowOpacity), radius: t.shadowRadius, y: t.shadowY)
    }
}

struct Btn: View {
    let t: Theme
    let title: String
    var primary = false
    var dimmed = false
    var full = false
    var body: some View {
        Text(title)
            .font(t.ui(13, primary ? .semibold : .regular))
            .foregroundStyle(primary ? t.onAccent : t.text)
            .padding(.horizontal, 14).frame(height: 28)
            .frame(maxWidth: full ? .infinity : nil)
            .background(RoundedRectangle(cornerRadius: t.controlRadius, style: .continuous)
                .fill(primary ? t.accent : t.raised))
            .overlay(RoundedRectangle(cornerRadius: t.controlRadius, style: .continuous)
                .strokeBorder(primary ? .clear : t.hairline, lineWidth: 1))
            .opacity(dimmed ? 0.45 : 1)
    }
}

struct Keycap: View {
    let t: Theme
    let k: String
    var body: some View {
        Text(k).font(t.ui(11, .medium)).foregroundStyle(t.text2)
            .frame(minWidth: 18, minHeight: 18).padding(.horizontal, 3)
            .background(RoundedRectangle(cornerRadius: 4).fill(t.raised))
            .overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(t.hairline, lineWidth: 1))
    }
}

struct Label2: View {
    let t: Theme
    let s: String
    var body: some View {
        Text(s.uppercased()).font(t.ui(10, .semibold)).kerning(0.8).foregroundStyle(t.text3)
    }
}
