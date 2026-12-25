import Foundation
import HCInput
import HCProtocol

/// The stale-click guard (design note § 2; vision-p2 M1; click-identity, ADR 0082). Kept: the front app / the
/// owner of the window under the point is the judged pid, our own windows that take clicks are refused (`busy`),
/// secure fields and Secure Input refuse typing, a drag must end on the judged app. Changed (ADR 0082): the
/// element is found again by identity (`CuIdentity`), not by its exact fingerprint (which ignores the window);
/// an input whose fingerprint no hit-test of this client judged keeps the exact rule.
/// A guard refusal: the reason, and for `stale` its closed sub-cause (v1.24, the step log's `stale_why`).
struct CuRefusal: Error, Equatable {
    var reason: InputReason
    var why: StaleWhy?

    static func stale(_ why: StaleWhy) -> CuRefusal { CuRefusal(reason: .stale, why: why) }
    static let busy = CuRefusal(reason: .busy)
    static let outOfRange = CuRefusal(reason: .outOfRange)
    static let secureField = CuRefusal(reason: .secureField)
    /// 2026-12-25: another app's window that takes clicks is on top at the point (nothing of it is `stale`).
    static let covered = CuRefusal(reason: .covered)

    /// The refusal for a point whose click target isn't the judged app: `covered` when another app's window
    /// takes the click there, `stale` (`app_at_point`) when no window is there or it can't be read.
    static func notOn(_ owner: CuApp?) -> CuRefusal { owner == nil ? .stale(.appAtPoint) : .covered }
}

extension CuInput {
    /// The passed step, with a click's point moved to the judged element's current centre when it moved; or
    /// the refusal.
    func guardTarget(_ passed: CuChecks.Passed, pid: Int32) -> Result<CuChecks.Passed, CuRefusal> {
        switch passed.body.member {
        case .type, .key, .holdKey, .paste:
            if let refusal = guardFocus(passed, pid: pid) { return .failure(refusal) }
            return .success(passed)
        default:
            return guardPointer(passed, pid: pid)
        }
    }

    private func guardFocus(_ passed: CuChecks.Passed, pid: Int32) -> CuRefusal? {
        let text = passed.body.member == .type || passed.body.member == .paste
        guard let front = world.frontApp(), front.pid == pid else { return .stale(.frontChanged) }
        if world.secureInputOn() { return .secureField }
        let focus = world.focused(pid)
        if focus?.secure == true, text { return .secureField }
        // security pass MEDIUM: text judged with no focus, but a focus showed up since: never judged
        guard let want = passed.body.fingerprint else {
            return text && focus != nil ? .stale(.focusChanged) : nil
        }
        guard let judged = checks.shots.judged.get(want) else {
            return focus?.fingerprint(owner: front.bundleID) == want ? nil : .stale(.fingerprintUnjudged)
        }
        guard judged.pid == pid, judged.owner == front.bundleID else { return .stale(.frontChanged) }
        let keys = passed.body.member == .key || passed.body.member == .holdKey
        let (same, now) = CuIdentity.focusMatches(judged.element, pid: pid, keys: keys, world: world)
        guard same else { return .stale(.focusChanged) }
        // the focus read last is the one typed into: never a secure one, never with Secure Input on
        if world.secureInputOn() || (text && now?.secure == true) { return .secureField }
        guard world.frontApp()?.pid == pid else { return .stale(.frontChanged) }
        return nil
    }

    private func guardPointer(_ passed: CuChecks.Passed, pid: Int32) -> Result<CuChecks.Passed, CuRefusal> {
        guard let point = passed.point else { return .failure(.outOfRange) }
        // Phase A: a window of ours that may take the click (a card, the task bar, a settings window) is over
        // the point: wait for the user (busy pauses the loop), never click into it.
        if world.ownCover(point) == .blocking { return .failure(.busy) }
        if let to = passed.to, world.ownCover(to) == .blocking { return .failure(.busy) }
        let found = world.appAt(point)
        guard let owner = found, owner.pid == pid else { return .failure(.notOn(found)) }
        // security pass MEDIUM 4: a drag must also end on the judged app (never the Dock or another app)
        if let to = passed.to {
            let end = world.appAt(to)
            if end?.pid != pid { return .failure(.notOn(end)) }
        }
        // a move or a scroll acts on the place, not on an element: the app under it is all that is judged;
        // security pass MEDIUM: a scroll judged on a value-bearing control (it changes a value) keeps identity
        if passed.body.member == .mouseMove { return .success(passed) }
        if passed.body.member == .scroll {
            let role = passed.body.fingerprint.flatMap { checks.shots.judged.get($0) }?.element.role
            if !Self.valued.contains(role ?? "") { return .success(passed) }
        }
        guard let want = passed.body.fingerprint else { return .success(passed) }
        // an input whose fingerprint no hit-test of this client judged keeps the exact rule
        guard let judged = checks.shots.judged.get(want) else {
            let now = world.element(pid, point)?.fingerprint(owner: owner.bundleID)
            return now == want ? .success(passed) : .failure(.stale(.fingerprintUnjudged))
        }
        guard judged.pid == pid, judged.owner == owner.bundleID else { return .failure(.stale(.appAtPoint)) }
        let move = Self.follows.contains(passed.body.member)
        let at: InputPoint
        switch CuIdentity.locate(judged.element, pid: pid, point: point, move: move, world: world) {
        case .at(let found): at = found
        case .stale(let why): return .failure(.stale(why))
        }
        if at == point { return .success(passed) }
        // moved: the new point gets the same window checks as the judged one
        if world.ownCover(at) == .blocking { return .failure(.busy) }
        let moved = world.appAt(at)
        guard moved?.pid == pid else { return .failure(.notOn(moved)) }
        return .success(
            CuChecks.Passed(
                body: passed.body, agent: passed.agent, pid: passed.pid, shot: passed.shot, point: at,
                to: passed.to))
    }

    /// The members whose point may follow the judged element to its current centre (a drag acts on the place,
    /// so it never moves; a move or scroll needs no element at all).
    /// Roles a scroll changes the value of (a slider, a stepper, a volume or value indicator).
    static let valued: Set<String> = ["AXSlider", "AXIncrementor", "AXValueIndicator"]

    static let follows: Set<CuMember> = [.leftClick, .rightClick, .middleClick, .doubleClick, .tripleClick]
}
