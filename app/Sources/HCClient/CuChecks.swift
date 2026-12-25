import Foundation
import HCCapture
import HCInput
import HCProtocol
import HCStop

/// vision-core: the client's last-line checks before any computer-use `input`, in a fixed order, first
/// failure wins (the act path's rows, F049): 1 stopped · 2 not armed · 3 ticket MAC · 4 arm id · 5 task fence ·
/// 6 expiry (and not far ahead) · 7 replay (recorded only now) · 8 Private mode · 9 own or excluded app
/// (handcuffs, password managers, hard-deny system apps) · 10 the user's hands (a key or button down: wait up
/// to 1 s, else `user_active`; vision-p2: any user input in the last 250 ms is `user_active` at once, and a
/// private browsing window in front is `private_window`). Then the shot: it must be one this client made (`stale`) and the point must map
/// inside it (`out_of_range`). The executor re-reads the latch and Live before every effect.
public struct CuChecks: Sendable {
    public static let ttlNs: Int64 = 2_000_000_000
    public static let inputWaitMs = 1000
    public static let inputStepMs = 20
    /// vision-p2: members that act on the system or open an app, not on one pid's element: the pid may be null
    /// (launch and open_url name the app to open; Spotlight and Spaces act on the front app's focus).
    /// sys-controls (ADR 0078): `window` names the app hard-deny resolved and finds its running pid itself.
    public static let appLevel: Set<CuMember> = [
        .launch, .openURL, .spotlight, .spaceLeft, .spaceRight, .window, .files, .integration,
    ]

    public struct Passed: Sendable {
        public let body: InputBody
        public let agent: String
        public let pid: Int32?
        public let shot: ShotFrame
        public let point: InputPoint?
        public let to: InputPoint?
    }

    let latch: StopLatch
    let arming: LiveArming
    let armTag: ArmTag
    let replay: ReplayWindow
    let fence: TaskFence?
    let shots: CuShots
    let world: CuWorld

    public init(
        latch: StopLatch, arming: LiveArming, armTag: ArmTag, replay: ReplayWindow, fence: TaskFence?,
        shots: CuShots, world: CuWorld
    ) {
        self.latch = latch
        self.arming = arming
        self.armTag = armTag
        self.replay = replay
        self.fence = fence
        self.shots = shots
        self.world = world
    }

    /// integrations (ADR 0085, security pass 2026-12-25): a change waiting behind the first macOS permission
    /// prompt must not land after the brain stopped waiting (60 s): past this since the step began, `expired`.
    public static let integrationWindowNs: Int64 = 55_000_000_000

    /// `held`, plus `expired` once `integrationWindowNs` passed since `startedNs` (the client's clock).
    public func held(agent: String, seq: Int64, startedNs: Int64) -> InputReason? {
        if let refusal = held(agent: agent, seq: seq) { return refusal }
        return world.nowNs() - startedNs > Self.integrationWindowNs ? .expired : nil
    }

    /// The latch, then Live, then the task fence: re-read before every effect.
    public func held(agent: String, seq: Int64) -> InputReason? {
        if latch.isStopped { return .stopped }
        if !arming.isLive { return .notArmed }
        if fence?.refuses(agent: agent, seq: seq) == true { return .replaced }
        return nil
    }

    public func run(_ message: HCMessage, _ body: InputBody) -> Result<Passed, InputReason> {
        if latch.checkAct() != nil { return .failure(.stopped) }
        if !arming.isLive { return .failure(.notArmed) }
        if world.verify(message) != nil { return .failure(.badTicket) }
        if !armTag.matches(body.armId) { return .failure(.badTicket) }
        if fence?.refuses(agent: message.agent, seq: body.taskSeq) == true { return .failure(.replaced) }
        let now = world.nowNs()
        if now > body.expiresNs || body.expiresNs - now > Self.ttlNs { return .failure(.expired) }
        switch replay.record(body.actionId, expiresNs: body.expiresNs, now: now) {
        case .fresh: break
        case .replayed: return .failure(.replayed)
        case .full: return .failure(.busy)
        }
        if world.privateMode() { return .failure(.privateMode) }
        let pid = body.app.pid.flatMap { Int32(exactly: $0) }
        if world.isOwn(pid ?? -1, body.app.bundleId) || CaptureExclusions.excluded(body.app.bundleId) {
            return .failure(.wrongApp)
        }
        if !Self.appLevel.contains(body.member), pid == nil { return .failure(.wrongApp) }
        // file-tools (ADR 0079): `files` args only on the `files` member, which is Finder's with no pid
        if (body.member == .files) != (body.args.files != nil) { return .failure(.unsupported) }
        if body.member == .files, body.app.bundleId != "com.apple.finder" || pid != nil {
            return .failure(.wrongApp)
        }
        // integrations (ADR 0085): `integration` args only on that member, whose app is the capability
        if (body.member == .integration) != (body.args.integration != nil) { return .failure(.unsupported) }
        if let args = body.args.integration,
            body.app.bundleId != "integration.\(args.capability.rawValue)" || pid != nil
        {
            return .failure(.wrongApp)
        }
        // vision-p2 (M3): never act while a private browsing window is in front (nor on one, for a pid'd step).
        if let front = world.frontApp(), world.privateWindow(front.pid) { return .failure(.privateWindow) }
        if let pid, world.privateWindow(pid) { return .failure(.privateWindow) }
        // vision-p2 (ADR 0076): the user moved, clicked or typed just now: yield at once, no waiting.
        if world.userActive() { return .failure(.userActive) }
        if let refusal = waitForHands(message.agent, body) { return .failure(refusal) }
        // v1.25: a map action names a map element, not a shot point (it may come with no fresh screenshot)
        if (body.member == .mapAct) != (body.args.map != nil) { return .failure(.unsupported) }
        if body.member == .mapAct {
            guard body.args.point == nil, body.args.to == nil else { return .failure(.unsupported) }
            let none = ShotFrame(
                displayID: 0, frame: CaptureRect(x: 0, y: 0, w: 0, h: 0), width: 0, height: 0)
            return .success(
                Passed(body: body, agent: message.agent, pid: pid, shot: none, point: nil, to: nil))
        }
        guard let shot = shots.get(body.shotId) else { return .failure(.stale) }
        var point: InputPoint?
        var to: InputPoint?
        if let p = body.args.point {
            guard let mapped = ScreenMap.toScreen(x: p.x, y: p.y, in: shot) else {
                return .failure(.outOfRange)
            }
            point = InputPoint(x: mapped.x, y: mapped.y)
        }
        if let p = body.args.to {
            guard let mapped = ScreenMap.toScreen(x: p.x, y: p.y, in: shot) else {
                return .failure(.outOfRange)
            }
            to = InputPoint(x: mapped.x, y: mapped.y)
        }
        return .success(Passed(body: body, agent: message.agent, pid: pid, shot: shot, point: point, to: to))
    }

    /// Row 10 (F120's rule): never post while the user holds a key or a button.
    func waitForHands(_ agent: String, _ body: InputBody) -> InputReason? {
        var waited = 0
        while world.userInputDown() {
            if waited >= Self.inputWaitMs { return .userActive }
            world.sleepMs(Self.inputStepMs)
            waited += Self.inputStepMs
            if let refusal = held(agent: agent, seq: body.taskSeq) { return refusal }
        }
        if waited > 0 && world.nowNs() > body.expiresNs { return .expired }
        return nil
    }
}
