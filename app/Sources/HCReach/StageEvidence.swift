import HCProtocol

// Window-server stage evidence (F179 (d), ADR 0031). Under Stage Manager an app parked in the strip still
// reports a normal AX window, and a hostile app can forge its AX frame to match its own strip thumbnail.
// So "is this app's window actually on stage" must come from facts the app doesn't control: the window
// server's list (owner pid, layer, on-screen, alpha, bounds; none of these need Screen Recording, only
// `kCGWindowName` does: WWDC19 session 701) and the display frames. AX frames can then only narrow `ok`.
//
// Measured (macOS 27.2, 1512-wide display): resting strip thumbnails 95×115 at (−177,238) and 138×158 at
// (−137,235), both mostly off every display. Strip-to-stage animation frames grow from 200×214 to about
// 700×590 and are larger than the size cap: those are refused by the AX-overlap rule (`onStage`), which
// still runs with Stage Manager on or unknown. Batch B re-measures hover/expanded thumbnails, many apps,
// multi-window groups, the Dock on the left and the largest display (docs/sprints/F179.md R6); if a
// thumbnail exceeds `stripThumbMax` or sits outside `stripBand`, revise these constants and the tests.

extension Reach {
    /// A window no larger than this in both dimensions, wholly inside a display's edge band, is a strip
    /// thumbnail shape.
    static let stripThumbMax = 240
    /// The band along a display's left and right edges where the strip lives (right when the Dock is left).
    static let stripBand = 240
    /// Below this alpha a window is not evidence (an invisible window proves nothing about what's shown).
    static let minAlpha = 0.5

    /// The app's windows that the window server shows on stage: owned by `pid`, layer 0, on screen,
    /// alpha ≥ 0.5, wider and taller than 1 pt, at least half on one display, and not strip-shaped there.
    /// No displays → no evidence. The only place in HCReach that filters on layer 0 and on-screen (G9).
    public static func stageEvidence(windows: [WindowFacts], pid: Int32, displays: [Rect]) -> [Rect] {
        windows.filter { window in
            guard window.ownerPID == pid, window.layer == 0, window.onScreen, let alpha = window.alpha,
                alpha >= minAlpha, window.bounds.w > 1, window.bounds.h > 1,
                let display = home(of: window.bounds, on: displays)
            else { return false }
            return !stripShaped(window.bounds, on: display)
        }.map(\.bounds)
    }

    /// The display holding the largest share of `bounds`, if that share is at least half of it.
    static func home(of bounds: Rect, on displays: [Rect]) -> Rect? {
        let total = Double(bounds.w) * Double(bounds.h)
        guard total > 0 else { return nil }
        let best = displays.map { ($0, shared($0, bounds)) }.max { $0.1 < $1.1 }
        guard let best, best.1 >= 0.5 * total else { return nil }
        return best.0
    }

    /// Small in both dimensions and, clipped to its display, wholly inside the left or right edge band.
    static func stripShaped(_ bounds: Rect, on display: Rect) -> Bool {
        guard bounds.w <= stripThumbMax, bounds.h <= stripThumbMax else { return false }
        let left = max(bounds.x, display.x)
        let right = min(bounds.x + bounds.w, display.x + display.w)
        let inLeftBand = left >= display.x && right <= display.x + stripBand
        let inRightBand = left >= display.x + display.w - stripBand && right <= display.x + display.w
        return inLeftBand || inRightBand
    }

    private static func shared(_ a: Rect, _ b: Rect) -> Double {
        let w = min(Double(a.x) + Double(a.w), Double(b.x) + Double(b.w)) - max(Double(a.x), Double(b.x))
        let h = min(Double(a.y) + Double(a.h), Double(b.y) + Double(b.h)) - max(Double(a.y), Double(b.y))
        return w > 0 && h > 0 ? w * h : 0
    }
}
