import Foundation
import HCInput
import HCProtocol

/// vision-core + vision-p2 (ADR 0075, ADR 0076): the app-level routes. Each opens or switches something
/// instead of acting on one element: `launch`, `open_url` (NSWorkspace, exactly the browser the gate resolved),
/// `spotlight` (⌘Space at the HID tap, then the query pasted into Spotlight; never Return) and `space_left` /
/// `space_right` (⌃← / ⌃→ at the HID tap). Each first waits for the user's typing pause (human decision (a):
/// keys the user is typing must never land in the app that comes forward), and each then waits for the front
/// app or Space to settle.
extension CuInput {
    static let settleStableMs = 300
    static let settleMaxMs = 2000
    static let settleStepMs = 50
    /// The longest a focus-moving step waits for the user's typing pause before it gives up `busy`.
    static let typingWaitMaxMs = 5000
    static let typingStepMs = 20
    /// How long Spotlight's window has to come up after ⌘Space.
    static let spotlightWaitMs = 1000
    static let spaceSettleMs = 300

    /// Opens (or brings forward) the app the gate resolved, then waits until the front app has stayed the same
    /// for `settleStableMs` (at most `settleMaxMs`): an activation that lands late must not flip the front app
    /// under the next step (live 2026-12-23: two launches, then every step refused `focus_changed`).
    func launch(_ passed: CuChecks.Passed) -> Outcome {
        let bundleID = passed.body.app.bundleId
        guard passed.body.args.text == bundleID else { return .failure(.badTicket) }
        guard case .trusted(let url) = world.launcher.trusted(bundleID) else { return .failure(.unsupported) }
        if let refusal = waitForTypingPause(passed) { return .failure(refusal) }
        guard world.launcher.open(url) else { return .failure(.failed) }
        settle(passed)
        return .success(())
    }

    /// An http(s) URL with a host and no userinfo, opened with exactly the app the gate resolved, and only if
    /// that app is one of the system's handlers for the URL (a browser).
    func openURL(_ passed: CuChecks.Passed) -> Outcome {
        guard let url = CuContext.webURL(passed.body.args.text) else { return .failure(.unsupported) }
        guard case .trusted(let app) = world.launcher.trusted(passed.body.app.bundleId),
            world.opensURL(url, app)
        else { return .failure(.unsupported) }
        if let refusal = waitForTypingPause(passed) { return .failure(refusal) }
        guard world.openURL(url, app) else { return .failure(.failed) }
        settle(passed)
        return .success(())
    }

    /// ⌘Space, Spotlight's window, then the query pasted into it. The gate judged the chord against the front
    /// app's focus: that app must still be in front.
    func spotlight(_ passed: CuChecks.Passed) -> Outcome {
        guard let query = passed.body.args.text, !query.isEmpty else { return .failure(.unsupported) }
        guard let front = world.frontApp() else { return .failure(.wrongApp) }
        if let pid = passed.pid, pid != front.pid { return .failure(.stale) }
        if world.secureInputOn() { return .failure(.secureField) }
        if let refusal = waitForTypingPause(passed) { return .failure(refusal) }
        let posted = ledger.chord(.spotlight, pid: front.pid)
        guard self.posted(posted) else { return .failure(failure(posted)) }
        var waited = 0
        var spotlight = world.spotlight()
        while spotlight == nil, waited < Self.spotlightWaitMs {
            if let refusal = held(passed) { return .failure(refusal) }
            world.sleepMs(Self.settleStepMs)
            waited += Self.settleStepMs
            spotlight = world.spotlight()
        }
        guard let pid = spotlight else { return .failure(.failed) }
        if let refusal = held(passed) { return .failure(refusal) }
        return pasteText(query, pid: pid, passed)
    }

    /// ⌃← or ⌃→, then a short wait for the Space animation.
    func space(_ chord: SystemChord, _ passed: CuChecks.Passed) -> Outcome {
        guard let front = world.frontApp() else { return .failure(.wrongApp) }
        if let pid = passed.pid, pid != front.pid { return .failure(.stale) }
        if let refusal = waitForTypingPause(passed) { return .failure(refusal) }
        let posted = ledger.chord(chord, pid: front.pid)
        guard self.posted(posted) else { return .failure(failure(posted)) }
        var waited = 0
        while waited < Self.spaceSettleMs, checks.held(agent: passed.agent, seq: passed.body.taskSeq) == nil {
            world.sleepMs(Self.settleStepMs)
            waited += Self.settleStepMs
        }
        return .success(())
    }

    /// Waits (polling) until the user hasn't pressed a key for 500 ms, at most `typingWaitMaxMs`, else `busy`.
    /// A stop, the end of Live, a newer task or the user's own input meanwhile ends the wait with that reason.
    func waitForTypingPause(_ passed: CuChecks.Passed) -> InputReason? {
        var waited = 0
        while !world.typingPaused() {
            if waited >= Self.typingWaitMaxMs { return .busy }
            if let refusal = held(passed) { return refusal }
            world.sleepMs(Self.typingStepMs)
            waited += Self.typingStepMs
        }
        return held(passed)
    }

    /// Bounded: returns when the front app was stable long enough, the budget ran out, or a stop landed.
    func settle(_ passed: CuChecks.Passed) {
        var last = world.frontApp()?.pid
        var stable = 0
        var waited = 0
        while waited < Self.settleMaxMs, stable < Self.settleStableMs,
            checks.held(agent: passed.agent, seq: passed.body.taskSeq) == nil
        {
            world.sleepMs(Self.settleStepMs)
            waited += Self.settleStepMs
            let now = world.frontApp()?.pid
            stable = now == last ? stable + Self.settleStepMs : 0
            last = now
        }
    }
}
