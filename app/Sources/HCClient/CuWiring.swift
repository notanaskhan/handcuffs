import AppKit
import Dispatch
import Foundation
import HCAccess
import HCBridge
import HCCapture
import HCInput
import HCProtocol
import HCReach
import HCStop
import HCTicket

/// vision-core: the computer-use service on the real backends. Built only by `ClientApp`; compiled, never run
/// by tests. Read-only AX (hit-test and attribute reads, no AX writes); input only through the HeldLedger.
enum CuWiring {
    struct Parts {
        let latch: StopLatch
        let arming: LiveArming
        let armTag: ArmTag
        let ledger: HeldLedger
        let workspace: RealWorkspace
        let privacy: PrivacyMirror
        let own: OwnApps
        let fence: TaskFence
        let send: @Sendable (HCMessage) -> Void
    }

    static let readTimeout = 0.25

    static func live(_ parts: Parts) -> CuService {
        let verifier = TicketVerifier(keySource: { HCBridge.HCClient.ticketKey() })
        let workspace = SendableWorkspace(parts.workspace)
        let presser = RealAXPressBackend()
        let editor = RealAXEditBackend()
        let hitTest = RealAXHitTest()
        let pointer = RealPointer()
        let frontmost = RealFrontmost()
        let own = parts.own
        let privacy = parts.privacy
        let app: @Sendable (Int32) -> CuApp? = { pid in
            workspace.base.runningApp(pid: pid).map {
                CuApp(pid: $0.pid, bundleID: $0.bundleID, name: $0.name)
            }
        }
        let read: @Sendable (AXNode) -> CuElement = { node in elementFacts(node, presser) }
        let world = CuWorld(
            nowNs: { Int64(clamping: DispatchTime.now().uptimeNanoseconds) },
            verify: { verifier.verify($0) }, privateMode: { privacy.state != .off },
            frontApp: { frontmost.ax().flatMap(app) },
            // security pass HIGH 1: the topmost window under the point at ANY layer (a click posted at the HID tap
            // goes to it: Dock, banners, system prompts, floating panels), skipping only our own click-through
            // windows; the gate and the stale-click guard then judge that window's app.
            appAt: { point in
                let top = workspace.base.windowsFrontToBack()?.first { window in
                    !own.pids.contains(window.ownerPID) && (window.alpha ?? 1) > 0
                        && PointerAim.contains(window.bounds, point)
                }
                return top.flatMap { app($0.ownerPID) }
            },
            element: { pid, point in
                hitTest.element(pid: pid, x: point.x, y: point.y, timeout: readTimeout).map(read)
            },
            focused: { pid in
                let root = presser.application(pid: pid)
                try? presser.setTimeout(root, seconds: readTimeout)
                return (try? editor.focusedElement(of: root)).flatMap { $0 }.map(read)
            },
            isOwn: { pid, bundle in own.contains(pid: pid, bundleID: bundle ?? "") },
            userInputDown: { UserInput.isDown() }, secureInputOn: { RealSecureInput.isOn() },
            sleepMs: { Thread.sleep(forTimeInterval: Double($0) / 1000) },
            pointer: { pointer.location() }, warp: { pointer.warp(to: $0) }, layout: RealKeyLayoutSource(),
            launcher: AppLauncher(
                trusted: { id in
                    switch Budget.run(ms: ActExecutor.trustBudgetMs, { LaunchTrust.trustedURL(bundleID: id) })
                    {
                    case .none: .timedOut
                    case .some(.none): .untrusted
                    case .some(.some(let url)): .trusted(url)
                    }
                }, isRunning: { LaunchTrust.isRunning($0, bundleID: $1) }, open: { LaunchTrust.open($0) }),
            paste: { text, keys in PasteboardSwap.paste(text, keys: keys) })
        let checks = CuChecks(
            latch: parts.latch, arming: parts.arming, armTag: parts.armTag, replay: ReplayWindow(),
            fence: parts.fence, shots: CuShots(), world: world)
        return CuService(
            checks: checks, input: CuInput(checks: checks, ledger: parts.ledger),
            capture: RealCaptureBackend(),
            send: parts.send)
    }

    /// Role, subrole, label (title > description > help), the frame, and whether an ancestor is a web area.
    static func elementFacts(_ node: AXNode, _ ax: RealAXPressBackend) -> CuElement {
        try? ax.setTimeout(node, seconds: readTimeout)
        func text(_ attr: AXAttr) -> String? {
            if case .string(let value)? = try? ax.attribute(node, attr, maxScalars: 80), !value.isEmpty {
                return value
            }
            return nil
        }
        var frame: AXRect?
        if case .point(let x, let y)? = try? ax.attribute(node, .position, maxScalars: 0),
            case .size(let w, let h)? = try? ax.attribute(node, .size, maxScalars: 0)
        {
            frame = AXRect(x: x, y: y, width: w, height: h)
        }
        var inWeb: Bool? = false
        var current: AXNode? = node
        for _ in 0..<32 {
            guard let at = current else { break }
            guard case .string(let role)? = try? ax.attribute(at, .role, maxScalars: 64) else {
                inWeb = nil
                break
            }
            if role == "AXWebArea" {
                inWeb = true
                break
            }
            current = (try? ax.linked(at, .parent)).flatMap { $0 }
        }
        let role = text(.role)
        let subrole = text(.subrole)
        let secure = role == "AXSecureTextField" || subrole == "AXSecureTextField"
        return CuElement(
            role: role, subrole: subrole, label: text(.title) ?? text(.description) ?? text(.help),
            near: near(node, ax), value: secure ? nil : text(.value), inWeb: inWeb, frame: frame)
    }

    /// The nearest named ancestor's label, at most three levels up (the AX path's `near`, for the send and spend
    /// checks on icon-only controls).
    static func near(_ node: AXNode, _ ax: RealAXPressBackend) -> String? {
        var current = (try? ax.linked(node, .parent)).flatMap { $0 }
        for _ in 0..<3 {
            guard let at = current else { return nil }
            for attr in [AXAttr.title, .description] {
                if case .string(let value)? = try? ax.attribute(at, attr, maxScalars: 80), !value.isEmpty {
                    return value
                }
            }
            current = (try? ax.linked(at, .parent)).flatMap { $0 }
        }
        return nil
    }
}

/// The user's pasteboard saved, our text pasted, then put back (design note § 4): every item and type is
/// copied out first; it is restored only if the change count is still the one our write made (the user
/// didn't copy something meanwhile). File promises and lazily provided data can't be kept (open question 6).
enum PasteboardSwap {
    static func paste(_ text: String, keys: () -> Bool) -> Bool {
        let board = NSPasteboard.general
        let saved: [[(NSPasteboard.PasteboardType, Data)]] = (board.pasteboardItems ?? []).map { item in
            item.types.compactMap { type in item.data(forType: type).map { (type, $0) } }
        }
        board.clearContents()
        guard board.setString(text, forType: .string) else { return false }
        let ours = board.changeCount
        let posted = keys()
        if board.changeCount == ours {
            board.clearContents()
            let items = saved.map { pairs -> NSPasteboardItem in
                let item = NSPasteboardItem()
                for (type, data) in pairs { item.setData(data, forType: type) }
                return item
            }
            if !items.isEmpty { board.writeObjects(items) }
        }
        return posted
    }
}
