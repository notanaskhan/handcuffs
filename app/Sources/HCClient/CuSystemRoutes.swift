import Foundation
import HCCapture
import HCInput
import HCProtocol

/// sys-controls (ADR 0078): the system controls. `media` posts one system media or volume key (HID tap, through
/// the ledger) while the app the gate judged it against is still in front. `window` arranges the focused window
/// of the running app the gate resolved (Accessibility, `CuWindows`), or for `minimize_all` hides every regular
/// app except handcuffs and the excluded ones (password managers, hard-deny system apps), re-reading the stop
/// latch, Live, the task fence and the user's input before each app. Window moves wait for the user's typing
/// pause first, like the other focus-moving routes (full screen and minimize can change the front app).
extension CuInput {
    func media(_ passed: CuChecks.Passed) -> Outcome {
        guard let key = MediaKey(rawValue: passed.body.args.text ?? "") else { return .failure(.unsupported) }
        guard let pid = passed.pid else { return .failure(.wrongApp) }
        guard let front = world.frontApp(), front.pid == pid, front.bundleID == passed.body.app.bundleId
        else {
            return .failure(.stale)
        }
        if let refusal = held(passed) { return .failure(refusal) }
        let posted = ledger.media(key, pid: front.pid)
        return self.posted(posted) ? .success(()) : .failure(failure(posted))
    }

    func window(_ passed: CuChecks.Passed) -> Outcome {
        guard let move = CuWindowMove(rawValue: passed.body.args.text ?? "") else {
            return .failure(.unsupported)
        }
        if move == .minimizeAll { return minimizeAll(passed) }
        let bundle = passed.body.app.bundleId
        guard let pid = world.windows.runningPid(bundle) else { return .failure(.notRunning) }
        if let want = passed.pid, want != pid { return .failure(.stale) }
        if refusesApp(pid, bundle) { return .failure(.wrongApp) }
        if world.privateWindow(pid) { return .failure(.privateWindow) }
        if let refusal = waitForTypingPause(passed) { return .failure(refusal) }
        let windows = world.windows
        let done: Bool
        switch move {
        case .fullScreen: done = windows.setFullScreen(pid, true)
        case .exitFullScreen: done = windows.setFullScreen(pid, false)
        case .minimize: done = windows.minimize(pid)
        case .tileLeft, .tileRight, .otherDisplay:
            guard let state = windows.window(pid), state.fullScreen != true else { return .failure(.failed) }
            let displays = windows.displays()
            let frame =
                move == .otherDisplay
                ? CuWindowLayout.other(state.frame, displays)
                : CuWindowLayout.tile(left: move == .tileLeft, state.frame, displays)
            guard let frame else { return .failure(.failed) }
            if let refusal = held(passed) { return .failure(refusal) }
            done = windows.setFrame(pid, frame)
        case .minimizeAll: return .failure(.unsupported)
        }
        return done ? .success(()) : .failure(.failed)
    }

    /// The gate judged the front app: it must still be in front. Then every regular app but ours and the
    /// excluded ones is hidden, one at a time, each after a fresh stop / Live / fence / user check.
    private func minimizeAll(_ passed: CuChecks.Passed) -> Outcome {
        guard let front = world.frontApp(), front.bundleID == passed.body.app.bundleId,
            passed.pid.map({ $0 == front.pid }) ?? true
        else { return .failure(.stale) }
        if let refusal = waitForTypingPause(passed) { return .failure(refusal) }
        for app in world.windows.regularApps() where !refusesApp(app.pid, app.bundleID ?? "") {
            if let refusal = held(passed) { return .failure(refusal) }
            _ = world.windows.hide(app.pid)
        }
        return held(passed).map { .failure($0) } ?? .success(())
    }

    /// Never handcuffs' own windows, a password manager or a hard-deny system app (CuChecks row 9's lists).
    private func refusesApp(_ pid: Int32, _ bundle: String) -> Bool {
        bundle.isEmpty || world.isOwn(pid, bundle) || CaptureExclusions.excluded(bundle)
    }
}
