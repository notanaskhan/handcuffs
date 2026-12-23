import AppKit
import Testing

@testable import HCOverlay

/// F069 test step 1 (§ 2.1, R2.6, R2.15, R2.16): the panel's configuration, by property. The panel is
/// constructed but never ordered front, made key or displayed; without a window server these skip visibly.
@MainActor
@Suite(.enabled(if: WindowServer.available, "needs a window-server session"))
struct OverlayPanelTests {
    @Test func borderlessNonActivatingAndNeverKeyOrMain() {
        let panel = OverlayPanel()
        #expect(panel.styleMask == [.nonactivatingPanel])
        #expect(!panel.styleMask.contains(.titled))
        #expect(!panel.canBecomeKey)
        #expect(!panel.canBecomeMain)
        #expect(panel.becomesKeyOnlyIfNeeded)
        #expect(!panel.isVisible && !panel.isKeyWindow)
    }

    @Test func clickThrough() {
        #expect(OverlayPanel().ignoresMouseEvents)
    }

    @Test func staysUpWhileOurAppIsInactive() {
        #expect(!OverlayPanel().hidesOnDeactivate)
    }

    /// R2.6: `isFloatingPanel` resets the level, so the level is set after it and asserted exactly.
    @Test func statusBarLevelExactlyAndNeverLayerZero() {
        let panel = OverlayPanel()
        #expect(panel.isFloatingPanel)
        #expect(panel.level == .statusBar)
        #expect(panel.level.rawValue != 0)
        #expect(panel.level.rawValue > NSWindow.Level.floating.rawValue)
    }

    @Test func spacesMissionControlCycleAndFullScreen() {
        #expect(
            OverlayPanel().collectionBehavior == [
                .canJoinAllSpaces, .transient, .ignoresCycle, .fullScreenAuxiliary,
            ])
    }

    @Test func drawsOnlyTheCursor() {
        let panel = OverlayPanel()
        #expect(!panel.isOpaque)
        #expect(panel.backgroundColor == .clear)
        #expect(!panel.hasShadow)
        #expect(panel.isExcludedFromWindowsMenu)
        #expect(!panel.isReleasedWhenClosed)
        #expect(panel.animationBehavior == .none)
        #expect(panel.contentView === panel.cursorView)
    }

    /// R2.15 (M27): decorative, never an accessibility element.
    @Test func neverAnAccessibilityElement() {
        let panel = OverlayPanel()
        #expect(!panel.isAccessibilityElement())
        #expect(!panel.cursorView.isAccessibilityElement())
    }
}

/// § 2.2: the default cursor, rendered off-screen into a bitmap (no window).
@MainActor
@Suite struct AgentCursorRenderingTests {
    static func pixels(_ colour: OverlayColour) throws -> NSBitmapImageRep {
        let view = AgentCursorView(frame: NSRect(origin: .zero, size: AgentCursorView.size))
        view.colour = colour
        let rep = try #require(view.bitmapImageRepForCachingDisplay(in: view.bounds))
        view.cacheDisplay(in: view.bounds, to: rep)
        return rep
    }

    static func rgba(_ rep: NSBitmapImageRep, x: Int, y: Int) -> (Double, Double, Double, Double) {
        let colour = rep.colorAt(x: x, y: y)?.usingColorSpace(.sRGB) ?? .clear
        return (colour.redComponent, colour.greenComponent, colour.blueComponent, colour.alphaComponent)
    }

    static func close(_ a: Double, _ b: Double) -> Bool { abs(a - b) <= 3.0 / 255 }

    /// Graphite: the hot spot is the Tile's sharp tip on the view's centre; the body hangs down-right (bitmap
    /// rows run top-down, and the view is flipped, so "down" is a larger row too).
    @Test func theTileHangsDownRightOfTheHotSpotInTheAgentColour() throws {
        let colour = try #require(OverlayColour(hex: "#5b8def"))
        let rep = try Self.pixels(colour)
        let scale = Double(rep.pixelsWide) / AgentCursorView.size.width
        let inside = Int((AgentCursorView.size.width / 2 + AgentCursorView.tile / 2) * scale)
        // vision-p2: the view is wider than high (the label room), so the row comes from the height
        let row = Int((AgentCursorView.size.height / 2 + AgentCursorView.tile * 0.16) * scale)
        let body = Self.rgba(rep, x: inside, y: row)
        #expect(Self.close(body.0, colour.red) && Self.close(body.1, colour.green))
        #expect(Self.close(body.2, colour.blue) && body.3 > 0.99)
        let topLeft = Self.rgba(rep, x: 2, y: 2)
        #expect(topLeft.3 < 0.01)
        let upLeftOfTip = Self.rgba(
            rep, x: rep.pixelsWide / 2 - Int(6 * scale), y: rep.pixelsHigh / 2 - Int(6 * scale))
        #expect(upLeftOfTip.3 < 0.01)
    }

    @Test func theDefaultAgentColourDrawsGraphitesSignalOrange() throws {
        let bad = OverlayColour.parse("#ZZZZZZ")
        #expect(bad == .fallback)
        let rep = try Self.pixels(bad)
        let scale = Double(rep.pixelsWide) / AgentCursorView.size.width
        let inside = Int((AgentCursorView.size.width / 2 + AgentCursorView.tile / 2) * scale)
        // vision-p2: the view is wider than high (the label room), so the row comes from the height
        let row = Int((AgentCursorView.size.height / 2 + AgentCursorView.tile * 0.16) * scale)
        let body = Self.rgba(rep, x: inside, y: row)
        let light =
            Self.close(body.0, OverlayColour.signal.red) && Self.close(body.2, OverlayColour.signal.blue)
        let dark =
            Self.close(body.0, OverlayColour.signalDark.red)
            && Self.close(body.2, OverlayColour.signalDark.blue)
        #expect(light || dark)
    }

    @Test func theGlideFitsItsBudget() {
        let origin = CGPoint.zero
        #expect(OverlayGeometry.glideSeconds(from: origin, to: origin) == 0.12)
        #expect(abs(OverlayGeometry.glideSeconds(from: origin, to: CGPoint(x: 400, y: 0)) - 0.22) < 1e-9)
        #expect(OverlayGeometry.glideSeconds(from: origin, to: CGPoint(x: 3000, y: 2000)) == 0.32)
    }

    @Test func neverAnAccessibilityElement() {
        #expect(!AgentCursorView(frame: .zero).isAccessibilityElement())
    }
}

/// Graphite: with `HC_RENDER_DIR` set, the cursor (at rest and in flight) is written over a plain field, with the
/// target ring drawn at its settled look, for the human to look at. Otherwise nothing is written.
@MainActor
@Suite struct AgentCursorBoardTests {
    @Test func writeTheCursorWhenAsked() throws {
        guard let dir = ProcessInfo.processInfo.environment["HC_RENDER_DIR"] else { return }
        for dark in [false, true] {
            let size = NSSize(width: 420, height: 140)
            let rep = try #require(
                NSBitmapImageRep(
                    bitmapDataPlanes: nil, pixelsWide: 840, pixelsHigh: 280, bitsPerSample: 8,
                    samplesPerPixel: 4,
                    hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0,
                    bitsPerPixel: 0))
            rep.size = size
            let appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
            appearance?.performAsCurrentDrawingAppearance {
                let back = dark ? NSColor(white: 0.12, alpha: 1) : NSColor(white: 0.96, alpha: 1)
                back.setFill()
                NSRect(origin: .zero, size: size).fill()
                let field = dark ? NSColor(white: 0.2, alpha: 1) : NSColor.white
                field.setFill()
                NSBezierPath(
                    roundedRect: NSRect(x: 20, y: 50, width: 240, height: 40), xRadius: 20, yRadius: 20
                )
                .fill()
                for (index, flying) in [false, true].enumerated() {
                    let view = AgentCursorView(frame: NSRect(origin: .zero, size: AgentCursorView.size))
                    view.appearance = appearance
                    view.flying = flying
                    let centre = NSPoint(x: index == 0 ? 200 : 340, y: 70)
                    if !flying {
                        let accent = view.fill()
                        let r = AgentCursorView.ringRadius
                        let ring = NSBezierPath(
                            ovalIn: NSRect(x: centre.x - r, y: centre.y - r, width: 2 * r, height: 2 * r))
                        accent.withAlphaComponent(0.12).setFill()
                        ring.fill()
                        accent.setStroke()
                        ring.lineWidth = 2
                        ring.stroke()
                    }
                    if let bits = view.bitmapImageRepForCachingDisplay(in: view.bounds) {
                        view.cacheDisplay(in: view.bounds, to: bits)
                        let rect = NSRect(
                            x: centre.x - view.bounds.midX, y: centre.y - view.bounds.midY,
                            width: view.bounds.width, height: view.bounds.height)
                        bits.draw(
                            in: rect, from: .zero, operation: .sourceOver, fraction: 1, respectFlipped: true,
                            hints: nil)
                    }
                }
            }
            NSGraphicsContext.restoreGraphicsState()
            let data = try #require(rep.representation(using: .png, properties: [:]))
            try data.write(to: URL(fileURLWithPath: "\(dir)/graphite-cursor-\(dark ? "dark" : "light").png"))
        }
    }
}
