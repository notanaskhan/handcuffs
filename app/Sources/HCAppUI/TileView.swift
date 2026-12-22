import AppKit
import HCAppCore
import SwiftUI

/// The Tile in SwiftUI panels (18–26 pt), drawn by `TileDrawing`. Motion per state follows docs/design.md:
/// the thinking dot pulses, the listening bars follow the mic, idle blinks; Reduce Motion swaps glyphs only.
struct TileView: View {
    let state: TileState
    var size: CGFloat = 18
    /// Errors use the character in grey (never orange).
    var ink: Color = .gText
    var cut: Color = .gSurface
    var level: Double?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        if reduceMotion || !(state == .thinking || state == .idle) {
            glyph(dot: 1, blink: false)
        } else {
            TimelineView(.animation(minimumInterval: 1.0 / 30)) { context in
                let t = context.date.timeIntervalSinceReferenceDate
                let pulse = 0.65 + 0.35 * cos(t * 2 * .pi / 0.9)
                glyph(dot: pulse, blink: state == .idle && t.truncatingRemainder(dividingBy: 6) < 0.08)
            }
        }
    }

    private func glyph(dot: Double, blink: Bool) -> some View {
        let ink = NSColor(ink).cgColor
        let cut = NSColor(cut).cgColor
        let badge = Graphite.accent.cgColor
        return Canvas { context, size in
            context.withCGContext { ctx in
                let look = TileDrawing.Look(
                    ink: ink, cut: cut, badge: badge, level: reduceMotion ? nil : level, dot: dot,
                    blink: blink)
                TileDrawing.draw(state, in: ctx, bounds: CGRect(origin: .zero, size: size), look: look)
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}

/// The status item's image: an 18 pt template glyph in system ink, so the menu bar tints it. Needs-you is the
/// one exception: its badge is the only colour the menu bar ever shows, so that image is drawn in the bar's
/// own ink (black or white, read from its appearance) with the orange badge, and is not a template.
@MainActor
public enum TileImage {
    public static let pointSize: CGFloat = 18

    public static func status(_ state: TileState, darkBar: Bool) -> NSImage {
        let size = NSSize(width: pointSize, height: pointSize)
        let badge = state == .needsYou
        let image = NSImage(size: size, flipped: true) { rect in
            guard let ctx = NSGraphicsContext.current?.cgContext else { return false }
            let ink: CGColor = badge ? (darkBar ? .white : .black) : .black
            let accent = darkBar ? Graphite.rgb(0xFF8A3D) : Graphite.rgb(0xC4470A)
            let look = TileDrawing.Look(ink: ink, cut: nil, badge: badge ? accent.cgColor : nil, level: nil)
            TileDrawing.draw(state, in: ctx, bounds: rect, look: look)
            return true
        }
        image.isTemplate = !badge
        return image
    }
}

/// The Tile as a plain AppKit view (not a control, never an accessibility element): the confirmation card's
/// header. Drawn in the text colour, with the accent badge for needs-you.
@MainActor
public final class TileGlyphView: NSView {
    public var state: TileState {
        didSet { needsDisplay = true }
    }

    public init(state: TileState) {
        self.state = state
        super.init(frame: NSRect(x: 0, y: 0, width: 26, height: 26))
        setAccessibilityElement(false)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("not used") }

    override public var isFlipped: Bool { true }
    override public var isOpaque: Bool { false }

    override public func draw(_ dirtyRect: NSRect) {
        guard let ctx = NSGraphicsContext.current?.cgContext else { return }
        effectiveAppearance.performAsCurrentDrawingAppearance {
            let look = TileDrawing.Look(
                ink: Graphite.text.cgColor, cut: Graphite.surface.cgColor, badge: Graphite.accent.cgColor,
                level: nil)
            TileDrawing.draw(state, in: ctx, bounds: bounds, look: look)
        }
    }
}
