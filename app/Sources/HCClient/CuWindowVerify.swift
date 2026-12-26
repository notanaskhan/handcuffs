import Foundation
import HCInput

/// fix-actions (launch test 2026-12-26): the `window` tool said done while nothing happened ("minimize Notes"
/// left AXMinimized false; "side by side" left the windows overlapping). Every window move now checks its
/// effect and falls back to the next route only when a route couldn't act, and reports `failed` when the effect
/// didn't show:
/// - minimize: one more of the app's windows reads minimized; routes in order: the AXMinimized write, the
///   window's own minimize button (AXPress), then ⌘M to the app (through the ledger);
/// - full screen / exit: the window's AXFullScreen reads the wanted value; the AX write, then ⌃⌘F;
/// - tile / other display: the window's frame is the computed one within `frameTolerance` (size, position and
///   size again in the AX write; a second write only when the first was refused). Stage Manager or an app's own minimum
///   size can keep a window off its half: that is reported, never called done.
/// Each check polls every `pollMs` for up to its settle time; a stop, Live off or a new task ends the wait.
extension CuInput {
    static let windowPollMs = 50
    static let windowSettleMs = 1000
    static let fullScreenSettleMs = 2500
    static let frameTolerance = 16.0

    func settled(_ passed: CuChecks.Passed, within ms: Int, _ check: () -> Bool) -> Bool {
        var waited = 0
        while !check() {
            if waited >= ms || held(passed) != nil { return false }
            world.sleepMs(Self.windowPollMs)
            waited += Self.windowPollMs
        }
        return true
    }

    /// Tries the routes in order; the next one only when the previous one reported it couldn't act. A route
    /// that acted but whose effect didn't show in time ends it `failed` (security review: never a second toggle
    /// of ⌃⌘F, never a second minimize that could take another window).
    func verified(
        _ passed: CuChecks.Passed, within ms: Int, routes: [() -> Bool], check: () -> Bool
    ) -> CuInput.Outcome {
        for route in routes {
            if let refusal = held(passed) { return .failure(refusal) }
            if route() {
                return settled(passed, within: ms, check) ? .success(()) : .failure(held(passed) ?? .failed)
            }
            if check() { return .success(()) }  // a route that said no but worked anyway
        }
        return .failure(held(passed) ?? .failed)
    }

    func minimizeVerified(_ passed: CuChecks.Passed, pid: Int32) -> CuInput.Outcome {
        let windows = world.windows
        guard let before = windows.minimizedCount(pid) else { return .failure(.failed) }
        let routes: [() -> Bool] = [
            { windows.minimize(pid) }, { windows.pressMinimize(pid) }, { keyChord("cmd+m", passed, pid) },
        ]
        return verified(passed, within: Self.windowSettleMs, routes: routes) {
            (windows.minimizedCount(pid) ?? before) > before
        }
    }

    func fullScreenVerified(_ passed: CuChecks.Passed, pid: Int32, on: Bool) -> CuInput.Outcome {
        let windows = world.windows
        let routes: [() -> Bool] = [
            { windows.setFullScreen(pid, on) }, { keyChord("ctrl+cmd+f", passed, pid) },
        ]
        return verified(passed, within: Self.fullScreenSettleMs, routes: routes) {
            windows.window(pid)?.fullScreen == on
        }
    }

    func frameVerified(_ passed: CuChecks.Passed, pid: Int32, _ frame: CuRect) -> CuInput.Outcome {
        let windows = world.windows
        let set: () -> Bool = { windows.setFrame(pid, frame) }
        return verified(passed, within: Self.windowSettleMs, routes: [set, set]) {
            windows.window(pid).map { Self.matches($0.frame, frame) } ?? false
        }
    }

    static func matches(_ got: CuRect, _ want: CuRect) -> Bool {
        abs(got.x - want.x) <= frameTolerance && abs(got.y - want.y) <= frameTolerance
            && abs(got.w - want.w) <= frameTolerance && abs(got.h - want.h) <= frameTolerance
    }

    /// One shortcut to the app (`postToPid`, through the ledger like any key step); false when it didn't post.
    func keyChord(_ text: String, _ passed: CuChecks.Passed, _ pid: Int32) -> Bool {
        guard let combo = KeyCombo.parse(text),
            case .success(let code) = KeyLayout.keycode(for: combo, source: world.layout)
        else { return false }
        let mods = Modifier.allCases.filter { combo.modifiers.contains($0) }
        let sent = withModifiers(mods, pid: pid, agent: passed.agent) {
            stroke(.key(code), text: [], passed, pid)
        }
        return (try? sent.get()) != nil
    }
}
