import AppKit
import SwiftUI

/// Graphite design tokens (docs/design.md direction A). Surfaces read only these. Colours are light/dark pairs
/// that follow the system appearance; panels are opaque (no blur, no vibrancy, no gradients, no glow).
public enum Graphite {
    public static let surface = pair(0xFFFFFF, 0x2A2A2D)
    public static let raised = pair(0xF4F4F6, 0x343437)
    public static let text = pair(0x1C1C1E, 0xF2F2F4)
    public static let text2 = pair(0x5B5B60, 0xA6A6AB)
    public static let text3 = pair(0x8A8A8F, 0x76767B)
    public static let accent = pair(0xC4470A, 0xFF8A3D)
    public static let onAccent = pair(0xFFFFFF, 0x1F0F04)
    public static let success = pair(0x1F7A36, 0x3DD263)
    public static let danger = pair(0xC4161C, 0xFF5A4F)
    public static let hairline = NSColor(name: nil) { appearance in
        appearance.isDark ? NSColor(white: 1, alpha: 0.12) : NSColor(white: 0, alpha: 0.10)
    }
    public static let shadow = NSColor(name: nil) { appearance in
        NSColor(white: 0, alpha: appearance.isDark ? 0.45 : 0.16)
    }

    // --- space, radius (4 pt grid) -------------------------------------------------------------------------
    public static let panelWidth: CGFloat = 320
    public static let panelPadding: CGFloat = 14
    public static let cardPadding: CGFloat = 16
    public static let rowGap: CGFloat = 7
    public static let sectionGap: CGFloat = 12
    public static let panelRadius: CGFloat = 12
    public static let controlRadius: CGFloat = 7
    public static let keycapRadius: CGFloat = 4

    // --- motion -------------------------------------------------------------------------------------------
    public static let stepIn = 0.14
    public static let captionIn = 0.09
    public static let captionOut = 0.12

    static func pair(_ light: UInt32, _ dark: UInt32) -> NSColor {
        NSColor(name: nil) { $0.isDark ? rgb(dark) : rgb(light) }
    }

    static func rgb(_ hex: UInt32) -> NSColor {
        NSColor(
            srgbRed: CGFloat((hex >> 16) & 0xFF) / 255, green: CGFloat((hex >> 8) & 0xFF) / 255,
            blue: CGFloat(hex & 0xFF) / 255, alpha: 1)
    }
}

extension NSAppearance {
    var isDark: Bool { bestMatch(from: [.aqua, .darkAqua]) == .darkAqua }
}

extension Color {
    static let gSurface = Color(nsColor: Graphite.surface)
    static let gRaised = Color(nsColor: Graphite.raised)
    static let gText = Color(nsColor: Graphite.text)
    static let gText2 = Color(nsColor: Graphite.text2)
    static let gText3 = Color(nsColor: Graphite.text3)
    static let gAccent = Color(nsColor: Graphite.accent)
    static let gOnAccent = Color(nsColor: Graphite.onAccent)
    static let gSuccess = Color(nsColor: Graphite.success)
    static let gHairline = Color(nsColor: Graphite.hairline)
    static let gShadow = Color(nsColor: Graphite.shadow)
}

/// The opaque Graphite card: solid surface, 1 px hairline, one soft shadow.
struct GraphiteCard: ViewModifier {
    var padding: CGFloat = Graphite.panelPadding

    func body(content: Content) -> some View {
        content
            .padding(padding)
            .background(
                RoundedRectangle(cornerRadius: Graphite.panelRadius, style: .continuous).fill(Color.gSurface)
            )
            .overlay(
                RoundedRectangle(cornerRadius: Graphite.panelRadius, style: .continuous)
                    .strokeBorder(Color.gHairline, lineWidth: 1)
            )
            .shadow(color: .gShadow, radius: 9, y: 8)
    }
}

extension View {
    func graphiteCard(padding: CGFloat = Graphite.panelPadding) -> some View {
        modifier(GraphiteCard(padding: padding))
    }
}

/// A small keycap ("esc", "⌃").
struct Keycap: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.system(size: 11, weight: .medium))
            .foregroundStyle(Color.gText2)
            .padding(.horizontal, 5)
            .frame(minWidth: 20, minHeight: 18)
            .background(
                RoundedRectangle(cornerRadius: Graphite.keycapRadius, style: .continuous).fill(Color.gRaised)
            )
            .overlay(
                RoundedRectangle(cornerRadius: Graphite.keycapRadius, style: .continuous)
                    .strokeBorder(Color.gHairline, lineWidth: 1))
    }
}

/// A sober Graphite button: raised fill, or the accent fill for the one primary choice.
struct GraphiteButtonStyle: ButtonStyle {
    var primary = false
    var tinted = false

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 13, weight: primary || tinted ? .semibold : .regular))
            .foregroundStyle(primary ? Color.gOnAccent : tinted ? Color.gAccent : Color.gText)
            .padding(.horizontal, 10)
            .frame(minHeight: 24)
            .background(
                RoundedRectangle(cornerRadius: Graphite.controlRadius, style: .continuous)
                    .fill(primary ? Color.gAccent : tinted ? Color.gAccent.opacity(0.12) : Color.gRaised)
            )
            .overlay(
                RoundedRectangle(cornerRadius: Graphite.controlRadius, style: .continuous)
                    .strokeBorder(primary || tinted ? Color.clear : Color.gHairline, lineWidth: 1)
            )
            .opacity(configuration.isPressed ? 0.7 : 1)
    }
}
