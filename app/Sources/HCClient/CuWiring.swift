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
/// by tests. Read-only AX (hit-test and attribute reads) except the window tool's pinned writes (CuWindowAX,
/// ADR 0078); input only through the HeldLedger.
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
        /// vision-p2: the user's own input, fed by the stop tap's `onActivity` (ClientApp).
        let screen: ScreenOwner
    }

    /// vision-p2 (ADR 0076): the process's one `ScreenOwner`, telling the brain about user input while Live.
    /// Phase A: input to our own windows (OwnInputFilter over `own`) is not the user taking over.
    static func screenOwner(
        arming: LiveArming, frontBundle: @escaping @Sendable () -> String?, own: OwnApps,
        workspace: SendableWorkspace, send: @escaping @Sendable (HCMessage) -> Void
    ) -> ScreenOwner {
        let pointer = RealPointer()
        let frontmost = RealFrontmost()
        let now: @Sendable () -> Int64 = { Int64(clamping: DispatchTime.now().uptimeNanoseconds) }
        let filter = OwnInputFilter(
            own: { own.pids }, pointer: { pointer.location() },
            windows: { workspace.base.windowsFrontToBack() },
            focused: { frontmost.ax() }, now: now)
        return ScreenOwner(
            now: now,
            notify: CuSystem.activitySender(isLive: { arming.isLive }, front: frontBundle, send: send),
            isOurs: { filter.isOurs($0) })
    }

    static let readTimeout = 0.25
    /// ADR 0082: Chromium's settle poll reads the page tree with the wiring's own read-only backend.
    static let webTree: @Sendable (Int32) -> CuWebFlag.Tree = { pid in
        CuIdentityWiring.webTree(pid, ax: RealAXPressBackend())
    }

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
        let reader = CuWindowReader(ax: presser, clock: { ProcessInfo.processInfo.systemUptime })
        let privates = PrivateWindowCache()
        let screen = parts.screen
        let ledger = parts.ledger
        let nowNs: @Sendable () -> Int64 = { Int64(clamping: DispatchTime.now().uptimeNanoseconds) }
        var world = CuWorld(
            nowNs: { Int64(clamping: DispatchTime.now().uptimeNanoseconds) },
            verify: { verifier.verify($0) }, privateMode: { privacy.state != .off },
            frontApp: {
                let mine = own.pids.union([ProcessInfo.processInfo.processIdentifier])
                return frontmost.axOrWindow(own: mine).flatMap(app)
            },
            // security pass HIGH 1: the topmost window under the point at ANY layer (a click posted at the HID tap
            // goes to it: Dock, banners, system prompts, floating panels), skipping our own windows (Phase A: the
            // client's and the menu-bar app's; screenshots leave them out too); the gate and the stale-click guard
            // then judge that window's app. Ours that may take the click are refused first (`ownCover`, CuInput).
            // 2026-12-25: other apps' click-through windows above the normal layer are passed over (clickTarget)
            appAt: { point in
                workspace.base.windowsFrontToBack().flatMap {
                    OwnWindows.clickTarget(at: point, windows: $0, own: own.pids) {
                        RealAXPointOwner().pid(x: point.x, y: point.y, timeout: 0.1)
                    }
                }.flatMap { app($0.ownerPID) }
            },
            element: { pid, point in
                CuIdentityWiring.hit(hitTest, presser, pid: pid, point: point, timeout: readTimeout).map {
                    deepest in
                    let (control, inside) = CuControl.promote(deepest, presser)
                    var facts = read(control)
                    facts.inside = inside
                    return facts
                }
            },
            focused: { pid in
                let root = presser.application(pid: pid)
                try? presser.setTimeout(root, seconds: readTimeout)
                return (try? editor.focusedElement(of: root)).flatMap { $0 }.map(read)
            },
            isOwn: { pid, bundle in own.contains(pid: pid, bundleID: bundle ?? "") },
            userInputDown: { Self.handsDown(screen: screen, ledger: ledger) },
            secureInputOn: { RealSecureInput.isOn() },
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
            paste: { text, keys in PasteboardSwap.paste(text, keys: keys) },
            userActive: { screen.userActive() }, typingPaused: { screen.typingPaused() },
            privateWindow: { pid in
                guard let bundle = app(pid)?.bundleID, CuContext.isBrowser(bundle) else { return false }
                return privates.answer(pid: pid, now: nowNs()) {
                    // M3 heuristic (ADR 0076; verify on the VM): an unreadable window is not called private.
                    guard let pass = reader.read(pid: pid) else { return false }
                    return CuContext.isPrivate(
                        bundleID: bundle, title: pass.title, toolbarLabels: pass.toolbarLabels)
                }
            },
            opensURL: { CuSystem.opensURL($0, $1) }, openURL: { CuSystem.openURL($0, $1) },
            spotlight: { CuSystem.spotlight(workspace) },
            windowContext: { app in
                reader.read(pid: app.pid).map {
                    CuWindowContext(title: $0.title, url: $0.address, controls: $0.controls)
                }
            }, windows: CuWindowAX.live(pressMinimize: { Self.pressMinimize(presser, $0) }),
            frontWindowFrame: { FileWiring.frontWindowFrame($0) },
            visibleApps: { FileWiring.visibleApps() })
        let selfPID = ProcessInfo.processInfo.processIdentifier
        world.ownCover = { point in
            // unreadable list: nothing known of ours (appAt then reads nothing either and the click is stale)
            workspace.base.windowsFrontToBack().map {
                OwnWindows.cover(at: point, windows: $0, own: own.pids, selfPID: selfPID)
            } ?? .none
        }
        world.chain = { pid, point in
            CuIdentityWiring.chain(
                CuIdentityWiring.hit(hitTest, presser, pid: pid, point: point, timeout: 0.1)
            ) { node in
                (try? presser.actionNames(of: node)).flatMap { $0 }
            }
        }
        world.snapshot = { pid in CuChangeWiring.snapshot(pid: pid, front: frontmost.ax(), ax: presser) }
        world.candidates = { pid, judged in CuIdentityWiring.candidates(pid, judged, read: read) }
        let checks = CuChecks(
            latch: parts.latch, arming: parts.arming, armTag: parts.armTag, replay: ReplayWindow(),
            fence: parts.fence, shots: CuShots(), world: world)
        let service = CuService(
            checks: checks, input: CuInput(checks: checks, ledger: parts.ledger),
            capture: RealCaptureBackend(),
            files: FileWiring.tools(
                home: FileManager.default.homeDirectoryForCurrentUser.path, bundlePath: Bundle.main.bundlePath
            ),
            // ADR 0085: no prompt here; IntegrationTools asks for a store's access the first time it's needed
            integrations: IntegrationTools(store: EventKitStore()), send: parts.send)
        MapWiring.attach(service, hitTest: hitTest, presser: presser) { pid in  // live map (v1.25)
            // v1.29: a Chromium browser or an Electron app waits for its page; any other app maps natively
            let app = workspace.base.runningApp(pid: pid)
            return ChromiumHints.isChromium(app?.bundleID)
                || ElectronDetect.isElectron(bundlePath: app?.bundlePath, fs: RealBundleFS())
        }
        return service
    }

    /// Role, subrole, label (title > description > help), the frame, and the ancestry facts (vision-p2).
    /// fix-actions (Hands): a key, button or modifier the user holds; only a chord modifier of ours that lost its
    /// key-up (our marked down, held 2 s, no user down since) is left out, and released.
    static func handsDown(screen: ScreenOwner, ledger: HeldLedger) -> Bool {
        let state = UserInput.state()
        let ours: (UInt16) -> Bool = {
            ledger.hasChorded($0) && screen.ourModifierHeld($0, forMs: Hands.stuckAfterMs)
        }
        let stuck = Hands.stuck(state, ours: ours)
        for code in stuck { ledger.releaseChordModifier(code) }
        return Hands.busy(state) { stuck.contains($0) }
    }

    /// fix-actions: the focused window's own minimize button, pressed through the act path's press seam.
    static func pressMinimize(_ ax: RealAXPressBackend, _ pid: Int32) -> Bool {
        let app = ax.application(pid: pid)
        try? ax.setTimeout(app, seconds: Double(CuWindowAX.timeout))
        guard let window = (try? ax.linked(app, .focusedWindow)).flatMap({ $0 }),
            let button = (try? ax.linked(window, .minimizeButton)).flatMap({ $0 })
        else { return false }
        return ax.press(button, .press) == .success
    }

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
        // vision-p2 (protocol v1.16): the ancestor chain up to the window, with the observation walk's rules
        // (HitAncestry): in_web, the modal container, the search landmark, the toolbar, the default button.
        var chain: [AncestorReads] = []
        var site: String?  // v1.19: the AXURL of the nearest AXWebArea up the chain (the page holding it)
        var webSeen = false
        var current: AXNode? = node
        for _ in 0..<HitAncestry.maxDepth {
            guard let at = current else { break }
            let raw: String? =
                if case .string(let role)? = try? ax.attribute(at, .role, maxScalars: 64) { role } else {
                    nil
                }
            let subrole = try? ax.attribute(at, .subrole, maxScalars: 64)
            // security pass MEDIUM: only the nearest web area (an iframe's own page), even when its URL is
            // unreadable; an outer page's host is never borrowed
            if !webSeen, raw == "AXWebArea" {
                webSeen = true
                if case .string(let url)? = try? ax.attribute(at, .url, maxScalars: 2048) { site = url }
            }
            let window = raw == "AXWindow"
            chain.append(
                AncestorReads(
                    role: raw, subrole: subrole,
                    defaultButton: window ? (try? ax.attribute(at, .defaultButton, maxScalars: 0)) : nil))
            if window || raw == nil { break }
            current = (try? ax.linked(at, .parent)).flatMap { $0 }
        }
        let role = text(.role)
        let subrole = text(.subrole)
        let secure = role == "AXSecureTextField" || subrole == "AXSecureTextField"
        let ancestry = HitAncestry.facts(chain: chain, secure: secure) { attr in
            try? ax.attribute(node, attr, maxScalars: 16)
        }
        // click-identity (ADR 0082): the element and its window, so the pre-post check finds this one again
        let window = (try? ax.linked(node, .window)).flatMap { $0 }
        let parent = (try? ax.linked(node, .parent)).flatMap { $0 }
        return CuElement(
            role: role, subrole: subrole, label: text(.title) ?? text(.description) ?? text(.help),
            near: near(node, ax), value: secure ? nil : text(.value), inWeb: ancestry.inWeb, frame: frame,
            ancestry: ancestry, site: site, node: node, window: window, parent: parent)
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
