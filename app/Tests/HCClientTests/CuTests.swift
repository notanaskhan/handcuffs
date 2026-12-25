import CoreGraphics
import Foundation
import HCAccess
import HCCapture
import HCInput
import HCInputTestSupport
import HCProtocol
import HCStop
import Testing

@testable import HCClient

/// vision-core: the client's computer-use checks and input on fakes (no screen, no real input).
final class CuRig: @unchecked Sendable {
    static let armID = "msg_armarmarm0001"
    static let pid: Int32 = 4242
    static let shotID = "shot_00000000000000aa"
    let latch = StopLatch()
    let arming = LiveArming()
    let armTag = ArmTag()
    let starts = FakeProcessStarts()
    let sink = FakeEventSink()
    let shots = CuShots()
    let ledger: HeldLedger
    var ticketOK = true
    var front = CuApp(pid: CuRig.pid, bundleID: "com.apple.Safari", name: "Safari")
    var under: CuApp? = CuApp(pid: CuRig.pid, bundleID: "com.apple.Safari", name: "Safari")
    var element: CuElement? = CuElement(
        role: "AXButton", subrole: nil, label: "Search", inWeb: true, frame: nil)
    var pasted: [String] = []
    var now: Int64 = 1_000
    // vision-p2
    var userActive = false
    var typingPaused = true
    var privatePids: Set<Int32> = []
    var spotlightPid: Int32?
    var trusted = false
    var handles = true
    var opened: [URL] = []
    var focus: CuElement?
    var focusSet = false
    // sys-controls (ADR 0078)
    var windows = CuWindows.none
    // Phase A: one of handcuffs' own windows over points left of `coverBelowX`
    var cover = OwnWindows.Cover.none
    var coverBelowX = Double.infinity
    var slept: [Int] = []
    var coverSequence: [OwnWindows.Cover] = []  // answers in order, then `cover`
    var coverReads = 0
    // click-identity (ADR 0082)
    var chainAt: @Sendable (InputPoint) -> [AXNode] = { _ in [] }
    var linkRoles: [AXNode: String] = [:]  // a chain element's role; unlisted ones are buttons
    var linkLabels: [AXNode: String] = [:]
    var found: [CuElement] = []
    var foundAfterMs = 0
    var focusAfterMs = 0
    var lateFocus: CuElement?

    init() {
        let arming = arming
        ledger = StopRelease.ledger(
            sink: sink, latch: latch, processStart: starts.source, isLive: { arming.isLive })
        _ = armTag.setOnce(Self.armID)
        _ = arming.tryArm()
        shots.add(
            Self.shotID,
            ShotFrame(
                displayID: 1, frame: CaptureRect(x: 0, y: 0, w: 1512, h: 982), width: 1024,
                height: 665))
    }

    var world: CuWorld {
        var made = CuWorld(
            nowNs: { [self] in now }, verify: { [self] _ in ticketOK ? nil : .badTicket },
            privateMode: { false },
            frontApp: { [self] in front }, appAt: { [self] _ in under }, element: { [self] _, _ in element },
            focused: { [self] _ in
                if let lateFocus, slept.reduce(0, +) >= focusAfterMs { return lateFocus }
                return focusSet ? focus : element
            },
            isOwn: { _, bundle in bundle?.hasPrefix("dev.handcuffs") == true },
            userInputDown: { false }, secureInputOn: { false }, sleepMs: { [self] in slept.append($0) },
            pointer: { nil },
            warp: { _ in true }, layout: FakeLayout(),
            launcher: AppLauncher(
                trusted: { [self] id in
                    trusted ? .trusted(URL(fileURLWithPath: "/Applications/\(id).app")) : .untrusted
                }, isRunning: { _, _ in false }, open: { _ in true }),
            paste: { [self] text, keys in
                pasted.append(text)
                return keys()
            },
            userActive: { [self] in userActive }, typingPaused: { [self] in typingPaused },
            privateWindow: { [self] pid in privatePids.contains(pid) },
            opensURL: { [self] _, _ in handles },
            openURL: { [self] url, _ in
                opened.append(url)
                return true
            },
            spotlight: { [self] in spotlightPid }, windows: windows)
        made.chain = { [self] _, point in
            chainAt(point).map { CuLink(node: $0, role: linkRoles[$0] ?? "AXButton", label: linkLabels[$0]) }
        }
        made.candidates = { [self] _, _ in slept.reduce(0, +) >= foundAfterMs ? found : [] }
        made.ownCover = { [self] point in
            coverReads += 1
            if let next = coverSequence.first {
                coverSequence.removeFirst()
                return next
            }
            return point.x < coverBelowX ? cover : .none
        }
        return made
    }

    var checks: CuChecks {
        CuChecks(
            latch: latch, arming: arming, armTag: armTag, replay: ReplayWindow(), fence: nil, shots: shots,
            world: world)
    }

    func message(
        _ member: String, args: [String: Any] = [:], fingerprint: String? = nil, appPid: Any = Int(CuRig.pid),
        bundle: String = "com.apple.Safari"
    ) throws -> HCMessage {
        var allArgs: [String: Any] = [
            "point": NSNull(), "to": NSNull(), "text": NSNull(), "direction": NSNull(),
            "amount": NSNull(), "repeat": NSNull(), "duration_ms": NSNull(), "mods": NSNull(),
            "files": NSNull(), "integration": NSNull(), "map": NSNull(),
        ]
        for (key, value) in args { allArgs[key] = value }
        let body: [String: Any] = [
            "action_id": "act_cu\(Int.random(in: 0...99999))", "decision_id": "dec_cu1",
            "ticket": String(repeating: "a", count: 64),
            "arm_id": Self.armID, "expires_ns": now + 1_000_000_000, "task_seq": 1, "shot_id": Self.shotID,
            "member": member, "args": allArgs,
            "app": ["bundle_id": bundle, "pid": appPid],
            "fingerprint": fingerprint ?? NSNull(),
        ]
        let line: [String: Any] = [
            "v": 1, "id": "msg_cutest00001", "type": "input", "agent": "agt_cli",
            "ts_ns": 1, "body": body,
        ]
        return try HCMessage.decode(line: try JSONSerialization.data(withJSONObject: line))
    }

    func run(_ message: HCMessage) -> Result<Void, InputReason> {
        guard case .input(let body) = message.body else { return .failure(.unsupported) }
        switch checks.run(message, body) {
        case .failure(let why): return .failure(why)
        case .success(let passed): return CuInput(checks: checks, ledger: ledger).execute(passed)
        }
    }
}

struct CuTests {
    @Test func aClickPostsDownAndUpAtTheMappedPointThroughTheLedger() throws {
        let rig = CuRig()
        let fp = rig.element!.fingerprint(owner: "com.apple.Safari")
        let got = rig.run(
            try rig.message("left_click", args: ["point": ["x": 512, "y": 0]], fingerprint: fp))
        #expect((try? got.get()) != nil)
        let events = rig.sink.events
        #expect(events.map(\.down) == [true, false])
        let x = try #require(events.first?.location?.x)
        #expect(abs(x - (512.5 * 1512 / 1024)) < 0.001)
        #expect(rig.ledger.held.isEmpty)
    }

    @Test func doubleClickCarriesTheClickState() throws {
        let rig = CuRig()
        _ = rig.run(try rig.message("double_click", args: ["point": ["x": 5, "y": 5]]))
        #expect(rig.sink.events.map(\.clickState) == [1, 1, 2, 2])
    }

    @Test func aChangedElementIsStaleAndNothingPosts() throws {
        let rig = CuRig()
        let got = rig.run(
            try rig.message(
                "left_click", args: ["point": ["x": 5, "y": 5]],
                fingerprint: "fp_0000000000000000"))
        #expect(got.failureValue == .stale)
        #expect(rig.sink.events.isEmpty)
    }

    // 2026-12-25: another app's window that takes the click on top is `covered`; no window there is `stale`
    @Test func anotherAppOnTopAtThePointIsCoveredAndNoWindowIsStale() throws {
        let rig = CuRig()
        rig.under = CuApp(pid: 7, bundleID: "com.other", name: "Other")
        #expect(
            rig.run(try rig.message("left_click", args: ["point": ["x": 5, "y": 5]])).failureValue == .covered
        )
        rig.under = nil
        #expect(
            rig.run(try rig.message("left_click", args: ["point": ["x": 5, "y": 5]])).failureValue == .stale)
        #expect(rig.sink.events.isEmpty)
    }

    @Test func refusalsComeBeforeAnyEffect() throws {
        let rig = CuRig()
        rig.ticketOK = false
        #expect(
            rig.run(try rig.message("left_click", args: ["point": ["x": 5, "y": 5]])).failureValue
                == .badTicket)
        let off = CuRig()
        _ = off.arming.end()
        #expect(
            off.run(try off.message("left_click", args: ["point": ["x": 5, "y": 5]])).failureValue
                == .notArmed)
        let out = CuRig()
        #expect(
            out.run(try out.message("left_click", args: ["point": ["x": 2000, "y": 5]])).failureValue
                == .outOfRange)
        let stopped = CuRig()
        _ = stopped.latch.trigger(reason: .doubleEsc)
        #expect(stopped.run(try stopped.message("key", args: ["text": "cmd+l"])).failureValue == .stopped)
        #expect([rig, off, out, stopped].allSatisfy { $0.sink.events.isEmpty })
    }

    @Test func aReplayedInputIsRefused() throws {
        let rig = CuRig()
        let checks = rig.checks
        let message = try rig.message("mouse_move", args: ["point": ["x": 5, "y": 5]])
        guard case .input(let body) = message.body else { return }
        #expect(checks.run(message, body).failureValue == nil)
        #expect(checks.run(message, body).failureValue == .replayed)
    }

    @Test func keysAndSystemCombos() throws {
        let rig = CuRig()
        #expect((try? rig.run(try rig.message("key", args: ["text": "cmd+l", "repeat": 2])).get()) != nil)
        #expect(rig.sink.events.filter { $0.input == .key(37) }.count == 4)  // l down/up twice
        #expect(rig.ledger.held.isEmpty)
        #expect(rig.run(try rig.message("key", args: ["text": "cmd+tab"])).failureValue == .unsupported)
    }

    @Test func typingPastesMoreThanOneCharacterAndRestores() throws {
        let rig = CuRig()
        // the gate binds the focus it judged
        let judged = rig.element!.fingerprint(owner: "com.apple.Safari")
        #expect(
            (try? rig.run(try rig.message("type", args: ["text": "lo-fi music"], fingerprint: judged)).get())
                != nil)
        #expect(rig.pasted == ["lo-fi music"])
        #expect(rig.sink.events.contains { $0.input == .modifier(.command) })
        let one = CuRig()
        _ = one.run(try one.message("type", args: ["text": "é"], fingerprint: judged))
        #expect(one.pasted.isEmpty && one.sink.events.first?.text == Array("é".utf16))
    }

    @Test func typingWithTheFocusInAnotherAppIsStale() throws {
        let rig = CuRig()
        rig.front = CuApp(pid: 9, bundleID: "com.other", name: nil)
        #expect(rig.run(try rig.message("type", args: ["text": "x"])).failureValue == .stale)
    }

    @Test func scrollAndDragUseMotion() throws {
        let rig = CuRig()
        _ = rig.run(
            try rig.message("scroll", args: ["point": ["x": 5, "y": 5], "direction": "down", "amount": 2]))
        #expect(rig.sink.motions.first?.kind == .scroll(dx: 0, dy: -6))
        let drag = CuRig()
        _ = drag.run(
            try drag.message("left_click_drag", args: ["point": ["x": 5, "y": 5], "to": ["x": 50, "y": 5]]))
        #expect(drag.sink.motions.count == CuInput.dragSteps && drag.ledger.held.isEmpty)
    }

    @Test func aStopMidHoldReleasesTheKey() throws {
        let rig = CuRig()
        let latch = rig.latch
        let slept = Box(0)
        var world = rig.world
        world.sleepMs = { _ in
            slept.update { $0 += 1 }
            if slept.get == 2 { _ = latch.trigger(reason: .doubleEsc) }
        }
        let checks = CuChecks(
            latch: rig.latch, arming: rig.arming, armTag: rig.armTag, replay: ReplayWindow(),
            fence: nil, shots: rig.shots, world: world)
        let message = try rig.message("hold_key", args: ["text": "shift", "duration_ms": 2000])
        guard case .input(let body) = message.body, case .success(let passed) = checks.run(message, body)
        else {
            Issue.record("checks refused")
            return
        }
        _ = CuInput(checks: checks, ledger: rig.ledger).execute(passed)
        #expect(rig.ledger.held.isEmpty)
    }

    @Test func hitFactsAndRefusals() throws {
        let rig = CuRig()
        let service = CuService(
            checks: rig.checks, input: CuInput(checks: rig.checks, ledger: rig.ledger),
            capture: NoCapture(), send: { _ in })
        let ok = service.hit(
            "msg_hit000000001", HitTestBody(shotId: CuRig.shotID, point: ShotPoint(x: 5, y: 5)))
        #expect(ok.status == .ok && ok.facts?.role == "AXButton" && ok.facts?.bundleId == "com.apple.Safari")
        let stale = service.hit("msg_hit000000002", HitTestBody(shotId: "shot_ffffffffffffffff", point: nil))
        #expect(stale.reason == .stale)
        rig.under = CuApp(pid: 3, bundleID: "com.1password.1password", name: nil)
        let denied = service.hit(
            "msg_hit000000003", HitTestBody(shotId: CuRig.shotID, point: ShotPoint(x: 5, y: 5)))
        #expect(denied.reason == .deniedApp && denied.facts == nil)
    }
}

struct NoCapture: DisplayCaptureBackend {
    func screenRecordingGranted() -> Bool { false }
    func mainDisplay() async throws(CaptureBackendError) -> DisplayFacts? { nil }
    func captureDisplay(
        _ displayID: UInt32, size: PixelSize, source: CaptureRect?, excluded: @Sendable (String) -> Bool
    ) async throws(CaptureBackendError) -> CGImage {
        throw .permissionDenied
    }
}

extension Result {
    var failureValue: Failure? {
        if case .failure(let error) = self { return error }
        return nil
    }
}

struct CuLaunchSettleTests {
    /// Two launches whose activations land out of order: the front app flips twice after `open`; the launch
    /// returns only once the front app has stayed put for 300 ms.
    @Test func launchWaitsForTheFrontAppToSettle() throws {
        let rig = CuRig()
        let fronts = Box<[Int32]>([1, 2, 1, 2, 2, 2, 2, 2, 2, 2, 2, 2])
        let sleeps = Box(0)
        var world = rig.world
        world.frontApp = {
            var next: Int32 = 2
            fronts.update { if !$0.isEmpty { next = $0.removeFirst() } }
            return CuApp(pid: next, bundleID: nil, name: nil)
        }
        world.sleepMs = { _ in sleeps.update { $0 += 1 } }
        world.launcher = AppLauncher(
            trusted: { _ in .trusted(URL(fileURLWithPath: "/Applications/Notes.app")) },
            isRunning: { _, _ in true }, open: { _ in true })
        let checks = CuChecks(
            latch: rig.latch, arming: rig.arming, armTag: rig.armTag, replay: ReplayWindow(), fence: nil,
            shots: rig.shots, world: world)
        let message = try rig.message("launch", args: ["text": "com.apple.Safari"], appPid: NSNull())
        guard case .input(let body) = message.body else { return }
        guard case .success(let passed) = checks.run(message, body) else {
            Issue.record("checks refused the launch")
            return
        }
        #expect((try? CuInput(checks: checks, ledger: rig.ledger).execute(passed).get()) != nil)
        // 3 flips, then 6 steady 50 ms reads (300 ms) before it returns; never the 2 s bound
        #expect(sleeps.get >= CuInput.settleStableMs / CuInput.settleStepMs)
        #expect(sleeps.get < CuInput.settleMaxMs / CuInput.settleStepMs)
    }
}

struct CuSecurityPassTests {
    @Test func aButtonIsNeverLeftDownAcrossSteps() throws {
        let rig = CuRig()
        let got = rig.run(try rig.message("left_mouse_down", args: ["point": ["x": 5, "y": 5]]))
        #expect(got.failureValue == .unsupported && rig.sink.events.isEmpty && rig.ledger.held.isEmpty)
    }

    @Test func aDragEndingOnAnotherAppIsRefused() throws {
        let rig = CuRig()
        var world = rig.world
        world.appAt = { point in
            point.x > 100 ? CuApp(pid: 77, bundleID: "com.apple.dock", name: "Dock") : rig.under
        }
        let checks = CuChecks(
            latch: rig.latch, arming: rig.arming, armTag: rig.armTag, replay: ReplayWindow(), fence: nil,
            shots: rig.shots, world: world)
        let message = try rig.message(
            "left_click_drag", args: ["point": ["x": 5, "y": 5], "to": ["x": 900, "y": 5]])
        guard case .input(let body) = message.body, case .success(let passed) = checks.run(message, body)
        else {
            Issue.record("checks refused")
            return
        }
        #expect(CuInput(checks: checks, ledger: rig.ledger).execute(passed).failureValue == .covered)
        #expect(rig.sink.events.isEmpty)
    }
}
