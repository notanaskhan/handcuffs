import Dispatch
import Foundation
import HCAccess
import HCBridge
import HCInput
import HCProtocol
import HCReach
import HCStop
import HCTicket

/// F049: the act path on the real backends. Built only by `ClientApp` (G2); compiled, never run by tests.
enum ActWiring {
    struct Parts {
        let latch: StopLatch
        let arming: LiveArming
        let ledger: HeldLedger
        let workspace: RealWorkspace
        let privacy: PrivacyMirror
        let own: OwnApps
        let steps: StepRecords
        let service: ObserveService
        let bringForwardInProgress: @Sendable () -> Bool
        let endLive: @Sendable () -> Void
        let onSleep: @Sendable () -> Void
        let armTag: ArmTag
        let sleepGap: SleepGap
        let lease: FocusLease
        let hold: HoldSlot
        /// F185: the process's one task fence (row 4b and every effect re-check).
        let fence: TaskFence
    }

    static func live(_ parts: Parts) -> ActPath {
        let latch = parts.latch
        let verifier = TicketVerifier(keySource: { HCBridge.HCClient.ticketKey() })
        let backend = RealAXBackend()
        let editor = RealAXEditBackend()
        let presser = RealAXPressBackend()
        let selector = RealAXSelectBackend()  // pointer-click ladder rung 3 (ADR 0071)
        let uptime: @Sendable () -> Int64 = { Int64(clamping: DispatchTime.now().uptimeNanoseconds) }
        let workspace = SendableWorkspace(parts.workspace)
        let privacy = parts.privacy
        let own = parts.own
        let service = parts.service
        let frontmost = RealFrontmost()
        let timed: @Sendable (AXNode) -> AXNode = { node in
            try? backend.setTimeout(node, seconds: WalkLimits.defaultCallTimeout)
            return node
        }
        let world = ActWorld(
            nowNs: uptime,
            verify: { verifier.verify($0) }, bringForwardInProgress: parts.bringForwardInProgress,
            privacy: { privacy.state },
            isOwn: { pid, bundle in own.contains(pid: pid ?? -1, bundleID: bundle) },
            frontmostPID: { frontmost.ax() },
            // F179 (d): the act path already runs on the observe queue, so PreActReach is called directly.
            preAct: { app in service.preAct(app) == .reachable },
            bounds: { pid in PreActBounds.of(workspace.base.windows(pid: pid)) },
            sleepMs: { Thread.sleep(forTimeInterval: Double($0) / 1000) },
            walk: { pid in ActWalk.rows(pid: pid, backend: backend, isCancelled: { latch.isStopped }) },
            focus: { pid in
                let app = timed(backend.application(pid: pid))
                let focused: AXNode?
                do {
                    focused = try editor.focusedElement(of: app)
                } catch {
                    return .unreadable
                }
                guard let node = focused.map(timed) else { return .none }
                return .element(node, owner: try? editor.ownerPID(of: node))
            },
            secureInputOn: { RealSecureInput.isOn() },
            userInputDown: { Hands.busy(UserInput.state(), sinceInputMs: UserInput.msSinceInput()) },
            layout: RealKeyLayoutSource(),
            edit: ActEdit(
                selectedRange: { try? editor.selectedRange(of: timed($0)) ?? nil },
                canSetSelectedText: { (try? editor.canSetSelectedText(timed($0))) ?? false },
                setSelectedText: { node, text in Self.write { try editor.setSelectedText(timed(node), text) }
                },
                value: { try? editor.stringValue(of: timed($0), maxUTF16: ActExecutor.readBackMax) ?? nil },
                canSetSelectedRange: { (try? editor.canSetSelectedRange(timed($0))) ?? false },
                setSelectedRange: { node, location, length in
                    Self.write {
                        try editor.setSelectedRange(timed(node), location: location, length: length)
                    }
                }, setFocused: { node in Self.write { try editor.setFocused(timed(node)) } }),
            launcher: AppLauncher(
                trusted: { id in
                    switch Budget.run(ms: ActExecutor.trustBudgetMs, { LaunchTrust.trustedURL(bundleID: id) })
                    {
                    case .none: .timedOut
                    case .some(.none): .untrusted
                    case .some(.some(let url)): .trusted(url)
                    }
                }, isRunning: { LaunchTrust.isRunning($0, bundleID: $1) },
                open: { LaunchTrust.open($0) }),
            press: ActPressIO(backend: { presser }, nowNs: uptime, selector: { selector }),
            pointer: pointerIO(presser, workspace, own))
        // F053: the process's one ArmTag, SleepGap, FocusLease and HoldSlot, shared with the bring-forward path.
        let armTag = parts.armTag
        let sleepGap = parts.sleepGap
        let checks = ActChecks(
            latch: latch, arming: parts.arming, armTag: armTag, replay: ReplayWindow(), steps: parts.steps,
            world: world, lease: parts.lease, hold: parts.hold, fence: parts.fence)
        return ActPath(
            queue: parts.service.queue, checks: checks,
            executor: ActExecutor(
                checks: checks, ledger: parts.ledger, endLive: parts.endLive, sleepGap: sleepGap,
                onSleep: parts.onSleep, note: { fputs($0 + "\n", stderr) }),
            sleepGap: sleepGap, armTag: armTag, onSleep: parts.onSleep)
    }

    /// pointer-click (ADR 0071): the real-pointer fallback's reads over the real backends.
    private static func pointerIO(
        _ presser: RealAXPressBackend, _ workspace: SendableWorkspace, _ own: OwnApps
    )
        -> ActPointerIO
    {
        let hitTest = RealAXHitTest()
        let pointer = RealPointer()
        let frame: @Sendable (AXNode) -> AXRect? = { node in
            try? presser.setTimeout(node, seconds: WalkLimits.defaultCallTimeout)
            guard case .point(let x, let y)? = try? presser.attribute(node, .position, maxScalars: 0),
                case .size(let w, let h)? = try? presser.attribute(node, .size, maxScalars: 0)
            else { return nil }
            return AXRect(x: x, y: y, width: w, height: h)
        }
        return ActPointerIO(
            frame: frame,
            windowFrame: { node in (try? presser.linked(node, .window)).flatMap { $0 }.flatMap(frame) },
            displays: { workspace.base.displays() ?? [] },
            windowStack: { workspace.base.windowsFrontToBack() },
            hit: { pid, point in
                hitTest.element(pid: pid, x: point.x, y: point.y, timeout: WalkLimits.defaultCallTimeout)
            },
            parent: { node in (try? presser.linked(node, .parent)).flatMap { $0 } },
            inert: { node in
                let read = try? presser.attribute(node, .role, maxScalars: 64)
                let role: String? = if case .string(let text)? = read { text } else { nil }
                return PointerAim.inert(
                    role: role, actions: (try? presser.actionNames(of: node)).flatMap { $0 })
            },
            location: { pointer.location() }, warp: { pointer.warp(to: $0) },
            msSinceUserMouse: { pointer.msSinceUserMouse() }, own: own.pids)
    }

    /// One AX write's report: a timeout or cannot-complete may still have written (ADR 0033 LOW 2).
    private static func write(_ body: () throws -> Void) -> ActEdit.Write {
        do {
            try body()
            return .written
        } catch let error as AXBackendError where error.isTimeout {
            return .timedOut
        } catch {
            return .failed
        }
    }
}

/// F049: a target's on-screen, layer-0 window bounds (window server facts only), sorted, for the settled
/// read: the same list at the step's observation and right before the act means the window was at rest.
public enum PreActBounds {
    public static func of(_ windows: [WindowFacts]?) -> [Rect] {
        (windows ?? []).filter { $0.onScreen && $0.layer == 0 }.map(\.bounds)
            .sorted { ($0.x, $0.y, $0.w, $0.h) < ($1.x, $1.y, $1.w, $1.h) }
    }
}

/// `RealWorkspace` behind `@unchecked Sendable`: it reads `NSRunningApplication` and the window list, both
/// safe off the main thread (as `WorkspaceFacts` in ClientApp).
final class SendableWorkspace: @unchecked Sendable {
    let base: RealWorkspace

    init(_ base: RealWorkspace) {
        self.base = base
    }
}
