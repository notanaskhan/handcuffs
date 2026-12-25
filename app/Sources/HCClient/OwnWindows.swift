import Foundation
import HCInput
import HCReach
import HCStop

/// Phase A (general-agent.md § 7 last bullet; ADR 0068 amendment 2026-12-24): handcuffs' own windows (this
/// client's cursor overlay, the menu-bar app's caption, step trail, cards, bars and settings windows) are never the
/// user's app. Pure rules over the window server's front-to-back list (bounds and layers only):
/// - `topOther`: the topmost visible window under a point that isn't ours; `clickTarget` (what `appAt`, the
///   hit-test and the stale-click guard, judges) passes over other apps' click-through windows above it, the
///   same app the model saw: screenshots leave our windows out.
/// - `cover`: whether one of ours sits over the point first, and what kind. This client's own windows (the cursor
///   overlay) never take clicks (`ignoresMouseEvents`, OverlayPanel). The app's step column sits at
///   `passThroughLayer` and is click-through unless the user's own pointer rests on it (HCAppCore's
///   `PanelHover`); every other window of ours (a card, the task bar, a settings window) may take the click.
/// - `userInputIsOurs`: a click or move whose topmost window is ours, or a key while one of ours has the
///   keyboard, is the user talking to handcuffs, never the user taking the Mac back (never `user_active`).
public enum OwnWindows {
    /// The app's step column's window layer (`NSWindow.Level.floating` + 1; HCAppCore `PanelHover.layer`, held
    /// equal by a client test).
    public static let passThroughLayer = 4

    public enum Cover: Equatable, Sendable {
        /// Nothing of ours over the point.
        case none
        /// Ours, and it lets the click through (the cursor overlay, or the step column).
        case passThrough
        /// Ours, and it may take the click (a card, the task bar, a settings window).
        case blocking
    }

    static func visible(_ window: WindowFacts, _ point: InputPoint) -> Bool {
        window.onScreen && (window.alpha ?? 1) > 0 && PointerAim.contains(window.bounds, point)
    }

    /// The topmost visible window under `point` that isn't ours (any layer).
    public static func topOther(at point: InputPoint, windows: [WindowFacts], own: Set<Int32>) -> WindowFacts?
    {
        windows.first { !own.contains($0.ownerPID) && visible($0, point) }
    }

    /// 2026-12-25 (live: a chat app's always-on-screen, fully transparent notification window at layer 20 over
    /// the right half of the screen made every click there `stale`): the window a click at `point` reaches, never
    /// ours. It is `topOther`, except that windows above the normal layer the window server lets clicks through
    /// (`ignoresMouseEvents`: no window-list key says so, and their kCGWindowAlpha is 1) are passed over.
    /// `hitPID` is the owner of the system-wide AX hit test at the point (the window server's own hit test, which
    /// skips click-through windows), read only when the top window is above the normal layer. Its answer is taken
    /// only when that app has a visible window under the point and every window passed over to reach it is
    /// above the normal layer; anything else (no answer, ours, a normal window in between) keeps `topOther`.
    public static func clickTarget(
        at point: InputPoint, windows: [WindowFacts], own: Set<Int32>, hitPID: () -> Int32?
    ) -> WindowFacts? {
        let others = windows.filter { !own.contains($0.ownerPID) && visible($0, point) }
        guard let top = others.first else { return nil }
        guard top.layer > 0, let hit = hitPID(), hit != top.ownerPID, !own.contains(hit) else { return top }
        for window in others {
            if window.ownerPID == hit { return window }
            if window.layer <= 0 { return top }  // a normal window of a third app is in between
        }
        return top
    }

    /// Ours over `point`, above the first window that isn't: the strongest kind found. This client's own
    /// windows don't count (they never take clicks); only the app's step column is `passThrough`.
    public static func cover(at point: InputPoint, windows: [WindowFacts], own: Set<Int32>, selfPID: Int32)
        -> Cover
    {
        var found = Cover.none
        for window in windows where visible(window, point) {
            guard own.contains(window.ownerPID) else { break }
            if window.ownerPID == selfPID { continue }  // the cursor overlay: never takes a click, no wait
            if window.layer != passThroughLayer { return .blocking }
            found = .passThrough
        }
        return found
    }

    /// The user's input went to one of our windows: a mouse event whose topmost window under the pointer is
    /// ours, or a key while one of ours has the keyboard focus. Unknown (no pointer, no list) is "not ours".
    /// This client's own windows are skipped (the cursor overlay lets every click through to the app below).
    public static func userInputIsOurs(
        _ kind: UserInputKind, pointer: InputPoint?, windows: [WindowFacts]?, focusedPID: Int32?,
        own: Set<Int32>,
        selfPID: Int32
    ) -> Bool {
        switch kind {
        case .key:
            return focusedPID.map(own.contains) ?? false
        case .mouse:
            // security pass MEDIUM (b): the step column may be ignoring the mouse (click-through until its next
            // check), so a click there can reach the app behind it: never counted as ours
            guard let pointer,
                let top = windows?.first(where: {
                    $0.ownerPID != selfPID && !($0.layer == passThroughLayer && own.contains($0.ownerPID))
                        && visible($0, pointer)
                })
            else { return false }
            return own.contains(top.ownerPID)
        }
    }
}
