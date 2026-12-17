import HCProtocol

// Stage Manager strip check (human batch A, 2026-12-17, macOS 27.2). An app parked in the strip still
// reports a normal AX window (FixtureApp: AX frame 51,207 900×732), but its only on-screen layer-0 CG window
// is the strip thumbnail (−177,238 95×115, partly off the left edge). On stage the CG bounds equal the AX
// frame. So with Stage Manager on (or unknown) an on-screen CG window only counts as reachable evidence
// when it covers one of the app's AX window frames.

extension Reach {
    /// The overlap needed on both sides: at least this share of the AX frame's area **and** of the CG
    /// window's area. The batch A thumbnail covers 0% of the frame (and is 1.7% of its area).
    static let stageOverlapShare = 0.5

    /// Whether some on-screen CG window (`visible`) is one of the app's AX windows at full size: their
    /// overlap is ≥ half of the AX frame and ≥ half of the CG window. AX frames with no area never match,
    /// and no frames means no evidence (false).
    public static func onStage(visible: [Rect], axFrames: [Rect]) -> Bool {
        let frames = axFrames.filter { $0.w > 0 && $0.h > 0 }
        return visible.contains { window in
            frames.contains { frame in
                let shared = overlapArea(window, frame)
                return shared >= stageOverlapShare * area(frame) && shared >= stageOverlapShare * area(window)
            }
        }
    }

    /// Areas in Double so huge or hostile bounds cannot overflow.
    private static func area(_ r: Rect) -> Double {
        Double(max(r.w, 0)) * Double(max(r.h, 0))
    }

    private static func overlapArea(_ a: Rect, _ b: Rect) -> Double {
        let w = min(Double(a.x) + Double(a.w), Double(b.x) + Double(b.w)) - max(Double(a.x), Double(b.x))
        let h = min(Double(a.y) + Double(a.h), Double(b.y) + Double(b.h)) - max(Double(a.y), Double(b.y))
        return w > 0 && h > 0 ? w * h : 0
    }
}
