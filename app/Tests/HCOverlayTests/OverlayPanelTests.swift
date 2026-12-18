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

    @Test func centreIsTheAgentColourAndTheFarCornerIsClear() throws {
        let colour = try #require(OverlayColour(hex: "#5b8def"))
        let rep = try Self.pixels(colour)
        let centre = Self.rgba(rep, x: rep.pixelsWide / 2, y: rep.pixelsHigh / 2)
        #expect(Self.close(centre.0, colour.red) && Self.close(centre.1, colour.green))
        #expect(Self.close(centre.2, colour.blue) && centre.3 > 0.99)
        // The bottom-right corner (bitmap rows run top-down): nothing drawn there.
        let corner = Self.rgba(rep, x: rep.pixelsWide - 1, y: rep.pixelsHigh - 1)
        #expect(corner.3 < 0.01)
    }

    @Test func aBadColourDrawsTheDefault() throws {
        let bad = OverlayColour.parse("#ZZZZZZ")
        #expect(bad == .fallback)
        let rep = try Self.pixels(bad)
        let centre = Self.rgba(rep, x: rep.pixelsWide / 2, y: rep.pixelsHigh / 2)
        #expect(
            Self.close(centre.2, OverlayColour.fallback.blue)
                && Self.close(centre.0, OverlayColour.fallback.red))
    }

    @Test func neverAnAccessibilityElement() {
        #expect(!AgentCursorView(frame: .zero).isAccessibilityElement())
    }
}
