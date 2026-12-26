import Foundation
import HCAccess
import HCInput
import HCProtocol
import HCReach
import HCStop

/// F049 (docs/sprints/F049.md § 2.1, Rev 2 V1/V9/V14): the client's last-line checks before any act, in a
/// fixed order, first failure wins. Pure over `ActWorld`; runs on the act queue (never the stop tap's).
///
/// Order (rows of the contract): 1 stopped · 2 not armed · 3 ticket MAC · 3b `live` and, for launch,
/// `args.bundle_id == app.bundle_id` · 4 arm id · 4b F185 task fence (`replaced`; before the replay record, so a
/// fenced act never burns its id) · 5 expiry (and not far in the future) · 6 replay (recorded
/// only now) · 7 bring-forward in progress · 8 Private mode · 9 own app — launch stops here — · 10 the pid
/// F120 row 9b: wait (bounded) while a user key or button is physically down, then expiry again ·
/// 10 the pid was observed this step · 11 frontmost unchanged since the step · 12 F179's `PreActReach` (verified pid,
/// same launch, window-server stage evidence; the one stage rule) plus the settled read · 13 gen not from the
/// future · 14 target unique by fingerprint · 15 secure
/// · 16 focus (owner pid, judged fingerprint) · 17 keys: parse, system combo, layout.
/// After every check that reads the OS (10–17) the latch and then `isLive` are read again ("R"): a stop or a
/// disarm that landed meanwhile wins. Only `run` makes a `Passed`, and only executors take one (G3).
public struct ActChecks: Sendable {
    public static let ttlNs: Int64 = 2_000_000_000
    public static let settleMs = 50

    public enum Verdict: Sendable {
        case refused(ActReason)
        case failed(ActReason)
        case passed(Passed)
    }

    /// What a passed act may act on. Built only here (fileprivate init).
    public struct Passed: Sendable {
        public let body: ActBody
        public let agent: String
        public let pid: Int32?
        public let target: AXNode?
        /// The focused element the ladder judged (keys, insert); nil when there was none.
        public let focus: AXNode?
        /// The resolved target's AX role (insert: only `ActChecks.textRoles`).
        public let targetRole: String?
        /// F057 LOW-2: the resolved target's label in that walk (the press compares it with S0).
        public let targetLabel: String?
        public let combo: KeyCombo?
        public let keycode: UInt16?
        /// F060 focus-first (`insert`, `set`): the target is an editable, non-secure text row that isn't the
        /// focus yet; `focus` is what is focused now (unchanged since judged). The executor focuses the target
        /// behind the effect gate and only then gets the typing `Passed` from `refocused(_:)`.
        public let focusFirst: Bool
        /// Engine R3 item 4: the walked target is web content (a tap clicks it for real, plan § 10.5).
        public let targetInWeb: Bool

        fileprivate init(
            body: ActBody, agent: String, pid: Int32?, target: AXNode?, focus: AXNode?, combo: KeyCombo?,
            keycode: UInt16?, targetRole: String? = nil, targetLabel: String? = nil, focusFirst: Bool = false,
            targetInWeb: Bool = false
        ) {
            self.focusFirst = focusFirst
            self.targetInWeb = targetInWeb
            self.targetRole = targetRole
            self.targetLabel = targetLabel
            self.body = body
            self.agent = agent
            self.pid = pid
            self.target = target
            self.focus = focus
            self.combo = combo
            self.keycode = keycode
        }
    }

    public static let textRoles: Set<String> = ["AXTextField", "AXTextArea", "AXSearchField", "AXComboBox"]
    static let targetedOps: Set<String> = ["press", "insert", "replace_range", "set", "pick"]
    /// F060: the put ops that may focus their target first.
    static let focusFirstOps: Set<String> = ["insert", "set"]

    let latch: StopLatch
    let arming: LiveArming
    let armTag: ArmTag
    let replay: ReplayWindow
    let steps: StepRecords
    let world: ActWorld
    /// F053: the process's one focus lease (row 7 takes it for the act; `ActPath` gives it back) and hold.
    let lease: FocusLease?
    let hold: HoldSlot?
    /// F185: the process's one task fence (row 4b and `held(for:)`); nil only in tests that predate it.
    let fence: TaskFence?

    public init(
        latch: StopLatch, arming: LiveArming, armTag: ArmTag, replay: ReplayWindow, steps: StepRecords,
        world: ActWorld, lease: FocusLease? = nil, hold: HoldSlot? = nil, fence: TaskFence? = nil
    ) {
        self.latch = latch
        self.arming = arming
        self.armTag = armTag
        self.replay = replay
        self.steps = steps
        self.world = world
        self.lease = lease
        self.hold = hold
        self.fence = fence
    }

    /// The latch, then Live: the re-read after every OS-reading check and before every effect.
    public func held() -> ActReason? {
        if latch.isStopped { return .stopped }
        if !arming.isLive { return .notArmed }
        return nil
    }

    /// F185: `held()`, then the task fence for this act's agent and `task_seq`. The executors' re-check before
    /// every down, every AX write and every launch poll: a `task_cancel` that landed meanwhile stops the act at
    /// its next effect boundary.
    public func held(for passed: Passed) -> ActReason? {
        if let refusal = held() { return refusal }
        return fenced(passed.agent, passed.body.taskSeq) ? .replaced : nil
    }

    func fenced(_ agent: String, _ seq: Int64) -> Bool { fence?.refuses(agent: agent, seq: seq) == true }

    public func run(_ message: HCMessage, _ body: ActBody) -> Verdict {
        if latch.checkAct() != nil { return .refused(.stopped) }
        if !arming.isLive { return .refused(.notArmed) }
        if world.verify(message) != nil { return .refused(.badTicket) }
        let op = body.args.op.rawValue
        if !body.live { return .refused(.badTicket) }
        if case .launch(let bundleID) = body.args, !Self.same(bundleID, body.app.bundleId) {
            return .refused(.badTicket)
        }
        if !armTag.matches(body.armId) { return .refused(.badTicket) }
        if fenced(message.agent, body.taskSeq) { return .refused(.replaced) }  // 4b (F185)
        let now = world.nowNs()
        if now > body.expiresNs || body.expiresNs - now > Self.ttlNs { return .refused(.expired) }
        switch replay.record(body.actionId, expiresNs: body.expiresNs, now: now) {
        case .fresh: break
        case .replayed: return .refused(.replayed)
        case .full: return .refused(.busy)
        }
        // Row 7 (F053): a bring or restore step running, or the focus lease taken, is `busy`. Row 7b: a hold the
        // user moved away from (or took over) refuses every further act.
        if world.bringForwardInProgress() { return .refused(.busy) }
        if let lease, !lease.tryTake(.act) { return .refused(.busy) }
        if hold?.movedAway == true { return .refused(.focusChanged) }
        if let refusal = privacy(body.app.bundleId) { return .refused(refusal) }
        let rawPID = body.app.pid.flatMap { Int32(exactly: $0) }
        if world.isOwn(rawPID, body.app.bundleId) { return .refused(.wrongApp) }
        if let refusal = held() { return .refused(refusal) }
        if let refusal = waitForUserInputUp(body) { return .refused(refusal) }  // 9b (F120)
        if op == "launch" {
            return .passed(
                Passed(
                    body: body, agent: message.agent, pid: nil, target: nil, focus: nil, combo: nil,
                    keycode: nil))
        }
        return local(message, body, pid: rawPID)
    }

    public static let inputWaitMs = 1000
    public static let inputStepMs = 20

    /// Row 9b (F120, spec S-7, contract Rev 1 E2): no input is posted while the user holds a key or a mouse
    /// button (a voice task's first act waits for the push-to-talk key's release). Before every OS-reading row,
    /// so rows 10–17 read fresh facts after a wait; the latch and Live are re-read each step; after a non-zero
    /// wait the expiry is judged again. Still down after `inputWaitMs`: `busy`.
    func waitForUserInputUp(_ body: ActBody) -> ActReason? {
        var waited = 0
        while world.userInputDown() {
            if waited >= Self.inputWaitMs { return .busy }
            world.sleepMs(Self.inputStepMs)
            waited += Self.inputStepMs
            if let refusal = held() { return refusal }
        }
        if waited > 0 && world.nowNs() > body.expiresNs { return .expired }
        return nil
    }

    /// Rows 10–17: the checks that read the app and the screen.
    private func local(_ message: HCMessage, _ body: ActBody, pid rawPID: Int32?) -> Verdict {
        guard let pid = rawPID, let step = steps.entry(pid: pid) else { return .refused(.unreachable) }
        let front = world.frontmostPID()
        // F053: a switch away seen here makes the hold's release leave everything alone.
        hold?.noteFront(front)
        guard let front, front == step.frontmostPID else {
            return .refused(held() ?? .focusChanged)
        }
        if let refusal = held() { return .refused(refusal) }
        if let refusal = settledReach(body.app, pid: pid, step: step) {
            return .refused(refusal)
        }
        if body.gen > steps.highestGen { return .refused(.stale) }
        let op = body.args.op.rawValue
        // F063 and chrome-typing (`set`): the judged focus too
        let typing = op == "keys" || op == "insert" || op == "replace_range" || op == "set"
        let needsWalk = Self.targetedOps.contains(op) || typing
        var rows: [ActWorld.WalkedRow] = []
        if needsWalk {
            guard let walked = world.walk(pid) else { return .refused(held() ?? .stale) }
            rows = walked
            if let refusal = held() { return .refused(refusal) }
        }
        var target: ActWorld.WalkedRow?
        if Self.targetedOps.contains(op) {
            guard let wanted = body.target?.fingerprint else { return .refused(.stale) }
            let matches = rows.filter { Self.same($0.fingerprint, wanted) }
            guard matches.count == 1 else { return .refused(.stale) }
            target = matches[0]
        }
        if target?.secure == true || (typing && world.secureInputOn()) { return .refused(.secureField) }
        if let refusal = held() { return .refused(refusal) }
        var focus: AXNode?
        var combo: KeyCombo?
        var focusFirst = false
        if typing {
            combo = op == "keys" ? keysCombo(body) : nil
            let mayFocus = Self.focusFirstOps.contains(op) && target.map(Self.focusable) == true
            switch judgeFocus(body, pid: pid, rows: rows, target: target, combo: combo, mayFocus: mayFocus) {
            case .failure(let refusal): return .refused(held() ?? refusal.reason)
            case .success(let judged): (focus, focusFirst) = judged
            }
            if let refusal = held() { return .refused(refusal) }
        }
        guard op == "keys" else {
            return .passed(
                Passed(
                    body: body, agent: message.agent, pid: pid, target: target?.node, focus: focus,
                    combo: nil, keycode: nil, targetRole: target?.role, targetLabel: target?.label,
                    focusFirst: focusFirst, targetInWeb: target?.inWeb ?? false))
        }
        guard let combo else { return .failed(.unsupported) }
        if SystemCombos.isSystem(combo) { return .refused(.wrongApp) }
        guard case .success(let code) = KeyLayout.keycode(for: combo, source: world.layout) else {
            return held().map { .refused($0) } ?? .failed(.unsupported)
        }
        if ReservedShortcuts.isReserved(combo, keycode: code) {  // F064 H2; a stop still wins (review f)
            return held().map { .refused($0) } ?? .refused(.wrongApp)
        }
        if let refusal = held() { return .refused(refusal) }
        return .passed(
            Passed(
                body: body, agent: message.agent, pid: pid, target: nil, focus: focus, combo: combo,
                keycode: code))
    }

    private func keysCombo(_ body: ActBody) -> KeyCombo? {
        guard case .keys(let combo) = body.args else { return nil }
        return KeyCombo.parse(combo)
    }

    /// Row 12: F179's PreActReach, fresh. When the window moved since the step's observation, it runs again
    /// `settleMs` later and the bounds must be unchanged (F179 note (c): animation frames never read
    /// reachable). The latch and Live are read again after each read (F179 security note for F049).
    private func settledReach(_ app: AppTarget, pid: Int32, step: StepRecords.Entry) -> ActReason? {
        let first = world.preAct(app)
        if let refusal = held() { return refusal }
        guard first else { return .unreachable }
        let bounds = world.bounds(pid)
        if let refusal = held() { return refusal }
        guard !bounds.isEmpty else { return .unreachable }
        if bounds == step.bounds { return nil }
        world.sleepMs(Self.settleMs)
        if let refusal = held() { return refusal }
        let second = world.preAct(app)
        if let refusal = held() { return refusal }
        let later = world.bounds(pid)
        if let refusal = held() { return refusal }
        return second && later == bounds ? nil : .unreachable
    }

    /// Row 16 (Rev 2 V9). The focused element must belong to the target pid. With a judged `focus_fp` it
    /// must be the one walked row with that fingerprint. Without one, `keys` is allowed only for a cmd/ctrl
    /// combo whose focused element is known not to be a text-entry role; `insert` always needs one, and its
    /// focused element must be the target itself.
    /// F060: with `mayFocus` (a put onto an editable, non-secure text row), a focus that isn't the target is
    /// not a refusal: no focus at all when the gate judged none, or the walked, non-secure element of the pid
    /// that is still the judged one, passes with `focusFirst`. Everything else is as before.
    private func judgeFocus(
        _ body: ActBody, pid: Int32, rows: [ActWorld.WalkedRow], target: ActWorld.WalkedRow?,
        combo: KeyCombo?,
        mayFocus: Bool = false
    ) -> Result<(AXNode?, Bool), FocusRefusal> {
        let shortcut = combo.map { !$0.modifiers.isDisjoint(with: [.command, .control]) } ?? false
        switch world.focus(pid) {
        case .unreadable: return .failure(FocusRefusal(.focusChanged))
        case .none:
            if mayFocus, body.focusFp == nil { return .success((nil, true)) }  // still no focus, as judged
            if body.focusFp != nil || target != nil || !shortcut {
                return .failure(FocusRefusal(.focusChanged))
            }
            return .success((nil, false))
        case .element(let node, let owner):
            guard owner == pid else { return .failure(FocusRefusal(.wrongApp)) }
            let row = rows.first { $0.node == node }
            if row?.secure == true { return .failure(FocusRefusal(.secureField)) }
            // Security pass MEDIUM/LOW: only away from the walked, non-secure element the gate judged; with no
            // judged focus, a focus that appeared since is the user's (never taken from them).
            if mayFocus, let target, target.node != node {
                guard let wanted = body.focusFp, let row, !row.secure, Self.same(row.fingerprint, wanted),
                    rows.filter({ Self.same($0.fingerprint, wanted) }).count == 1
                else { return .failure(FocusRefusal(.focusChanged)) }
                return .success((node, true))
            }
            if let wanted = body.focusFp {
                guard let row, Self.same(row.fingerprint, wanted),
                    rows.filter({ Self.same($0.fingerprint, wanted) }).count == 1
                else { return .failure(FocusRefusal(.focusChanged)) }
            } else {
                guard target == nil, shortcut, let row, !Self.textRoles.contains(row.role) else {
                    return .failure(FocusRefusal(.focusChanged))
                }
            }
            if let target, target.node != node { return .failure(FocusRefusal(.focusChanged)) }
            return .success((node, false))
        }
    }

    /// F060: a text role, not secure.
    static func focusable(_ row: ActWorld.WalkedRow) -> Bool { !row.secure && textRoles.contains(row.role) }

    /// F060: after the executor's focus write, the typing `Passed`, only when the pid's focus is now exactly the
    /// target (same element, owned by the pid) and the latch, Live and the task fence still hold; else nil.
    func refocused(_ passed: Passed) -> Passed? {
        guard passed.focusFirst, let target = passed.target, let pid = passed.pid, held(for: passed) == nil,
            case .element(let node, let owner) = world.focus(pid), owner == pid, node == target,
            held(for: passed) == nil
        else { return nil }
        return Passed(
            body: passed.body, agent: passed.agent, pid: pid, target: target, focus: node, combo: nil,
            keycode: nil, targetRole: passed.targetRole, targetLabel: passed.targetLabel,
            targetInWeb: passed.targetInWeb)
    }

    struct FocusRefusal: Error {
        let reason: ActReason
        init(_ reason: ActReason) { self.reason = reason }
    }

    private func privacy(_ bundleID: String) -> ActReason? {
        switch world.privacy() {
        case .off: nil
        case .invalid: .privateMode
        case .app(let only): PrivateLatch.same(bundleID, only) ? nil : .privateMode
        }
    }

    /// Byte-for-byte equality (never Unicode equivalence), as everywhere ids are compared.
    static func same(_ lhs: String, _ rhs: String) -> Bool { Array(lhs.utf8) == Array(rhs.utf8) }
}
