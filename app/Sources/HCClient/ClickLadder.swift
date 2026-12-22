import Foundation
import HCAccess
import HCProtocol

/// pointer-click (ADR 0071; live 02:35 YouTube in Chrome, 03:12 "Music" in Music.app: `tap` failed `unsupported`):
/// the click ladder for a tap on any kind of element. `ActPress` takes the rungs in order and moves to the next
/// one only when a rung did nothing (not offered, or the AX call answered unsupported / not implemented). A rung
/// that may have acted ends the tap with its read-back (`no_effect` goes back to be re-planned and gated: a
/// second rung after an action that may have landed could fire a Send twice; security pass HIGH).
/// 1. `press`: AXPress on the target, when it offers AXPress (never a row or cell: rung 3 is their click).
/// 2. `ancestorPress`: the target offers no AXPress (a static text or image inside a button, link or cell):
///    AXPress on the nearest ancestor within `ancestorDepth` that offers it, only when that ancestor is enabled,
///    not secure, not a window control, not a container, and carries no label or the target's own label (so it
///    is the control the gate judged, never a different one).
/// 3. `select`: a selectable row (`AXRow`, within `ancestorDepth`, else the target `AXCell`): one
///    `kAXSelectedAttribute = true` write (a sidebar or list "click"); verified when the row reads selected.
/// 4. `showMenu` / `pick`: a pop-up or menu button offering AXShowMenu, a menu item offering AXPick.
/// 5. the real pointer (`PointerClick`), with all of its own checks.
struct ClickLadder {
    enum Rung {
        /// One AX action on `node`; `snapshot` is the node's S0 for the read-back.
        case act(AXNode, AXActName, ClickVia, ReadBack.Snapshot)
        case select(AXNode, ReadBack.Snapshot)
    }

    static let ancestorDepth = 3
    static let rowRoles: Set<String> = ["AXRow", "AXCell"]
    static let menuRoles: Set<String> = ["AXPopUpButton", "AXMenuButton"]

    let io: ActPressIO
    let target: AXNode
    let pid: Int32
    let walkedRole: String
    let walkedLabel: String?
    let before: ReadBack.Snapshot
    let stop: () -> Bool
    private var step = 0

    init(
        io: ActPressIO, target: AXNode, pid: Int32, walkedRole: String, walkedLabel: String?,
        before: ReadBack.Snapshot, stop: @escaping () -> Bool
    ) {
        self.io = io
        self.target = target
        self.pid = pid
        self.walkedRole = walkedRole
        self.walkedLabel = walkedLabel
        self.before = before
        self.stop = stop
    }

    /// The next rung to try, or nil (then the pointer).
    mutating func next() -> Rung? {
        while step < 4 {
            step += 1
            if stop() { return nil }
            let found: Rung? =
                switch step {
                case 1: own()
                case 2: ancestor()
                case 3: row()
                default: menu()
                }
            if let found { return found }
        }
        return nil
    }

    private func own() -> Rung? {
        guard !Self.rowRoles.contains(walkedRole), !PointerClick.neverRoles.contains(walkedRole),
            ActPress.offersPress(before)
        else { return nil }
        return .act(target, .press, .press, before)
    }

    private func ancestor() -> Rung? {
        guard !ActPress.offersPress(before), !Self.rowRoles.contains(walkedRole) else { return nil }
        var node = target
        for _ in 0..<Self.ancestorDepth {
            guard let up = io.parent(node), !stop() else { return nil }
            node = up
            let shot = io.snapshot(up, pid, true, stop)
            guard case .value(let role) = shot.role, !Self.rowRoles.contains(role),
                !PointerClick.neverRoles.contains(role)
            else { return nil }
            guard ActPress.offersPress(shot) else { continue }
            return Self.sameControl(shot, walkedLabel: walkedLabel)
                ? .act(up, .press, .ancestorPress, shot) : nil
        }
        return nil
    }

    /// The pressable ancestor is the judged control: enabled, readable, not secure, not a window control, and
    /// labelled like the target (or not at all).
    static func sameControl(_ shot: ReadBack.Snapshot, walkedLabel: String?) -> Bool {
        guard case .value(let role) = shot.role else { return false }
        let subrole: String?
        switch shot.subrole {
        case .unknown: return false
        case .missing: subrole = nil
        case .value(let text): subrole = text
        }
        return controlOK(shot, role: role, subrole: subrole, walkedLabel: walkedLabel)
    }

    private static func controlOK(
        _ shot: ReadBack.Snapshot, role: String, subrole: String?, walkedLabel: String?
    )
        -> Bool
    {
        if SecureGuard.isSecure(role: role, subrole: subrole) { return false }
        if let subrole, ActPress.windowControls.contains(subrole) { return false }
        if ReadBack.isWindowControl(shot) || shot.enabled != .value(.bool(true)) { return false }
        let label = ReadBack.label(shot)
        return label == nil || ReadBack.sameLabel(walked: walkedLabel, now: label)
    }

    private func row() -> Rung? {
        var node = target
        var role: String? = walkedRole
        for depth in 0...Self.ancestorDepth {
            if depth > 0 {
                guard let up = io.parent(node), !stop() else { break }
                node = up
                let shot = io.snapshot(up, pid, false, stop)
                guard case .value(let found) = shot.role, !PointerClick.neverRoles.contains(found) else {
                    break
                }
                role = found
            }
            if role == "AXRow" { return selectable(node) }
        }
        return walkedRole == "AXCell" ? selectable(target) : nil
    }

    private func selectable(_ node: AXNode) -> Rung? {
        guard io.canSelect(node), !stop() else { return nil }
        return .select(node, node == target ? before : io.snapshot(node, pid, false, stop))
    }

    private func menu() -> Rung? {
        guard case .value(let names) = before.actions else { return nil }
        if Self.menuRoles.contains(walkedRole), names.contains(AXActName.showMenu.name),
            !names.contains(AXActName.press.name)
        {
            return .act(target, .showMenu, .showMenu, before)
        }
        if walkedRole == "AXMenuItem", names.contains(AXActName.pick.name),
            !names.contains(AXActName.press.name)
        {
            return .act(target, .pick, .pick, before)
        }
        return nil
    }
}

/// pointer-click ladder rung 3: one `kAXSelectedAttribute = true` write on a selectable row, behind the effect
/// gate; verified when the row then reads selected (already selected: verified, nothing written).
struct SelectRow {
    typealias Outcome = ActExecutor.Outcome

    static let waitMs = 300
    static let pollMs = 10

    let executor: ActExecutor
    private var checks: ActChecks { executor.checks }
    private var world: ActWorld { executor.world }

    func run(_ row: AXNode, _ passed: ActChecks.Passed) -> Outcome {
        let io = world.press
        if io.isSelected(row) == true {
            return Outcome(status: .verified, reason: nil, actUs: 0, verifyUs: 0, via: .select)
        }
        if let refusal = executor.gate(passed) { return .refused(refusal) }
        let start = world.nowNs()
        let wrote = io.select(row)
        let written = world.nowNs()
        let act = ActExecutor.micros(written - start)
        if wrote == .failed { return Outcome(status: .failed, reason: .axError, actUs: act, via: .select) }
        var waited = 0
        while true {
            if checks.held(for: passed) != nil {  // the write may have landed: never "nothing happened"
                return Outcome(status: .unverifiable, reason: nil, actUs: act, via: .select)
            }
            if io.isSelected(row) == true {
                executor.note("tap.select \(passed.body.actionId) \(waited)ms")
                return Outcome(
                    status: .verified, reason: nil, actUs: act,
                    verifyUs: ActExecutor.micros(since: written, world),
                    via: .select)
            }
            if waited >= Self.waitMs {
                let status: ActStatus = wrote == .timedOut ? .unverifiable : .failed
                return Outcome(
                    status: status, reason: status == .failed ? .noEffect : nil, actUs: act, via: .select)
            }
            world.sleepMs(Self.pollMs)
            waited += Self.pollMs
        }
    }
}
