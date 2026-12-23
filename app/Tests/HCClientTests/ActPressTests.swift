import Foundation
import HCAccess
import HCAccessTestSupport
import HCClient
import HCProtocol
import Testing

/// F057 (docs/sprints/F057.md § 4.2 T1–T9, § 14): `press` through the real ladder (`ActWalk.rows`) and the
/// press seam over one FakeAXBackend. Every test also checks: no key, mouse, AX write or launch.
@Suite(.serialized) struct ActPressTests {
    // T1 (S1)
    @Test func pressingIncrementIsVerified() throws {
        let bench = PressBench()
        bench.scene.pressIncrements()
        let message = try bench.act()
        let outcome = bench.rig.answer(message)
        #expect(outcome.status == .verified && outcome.reason == nil, "\(outcome.label)")
        #expect(bench.backend.presses == [bench.scene.target])
        #expect(outcome.actUs != nil && outcome.verifyUs != nil)
        #expect(bench.backend.elements[bench.scene.counter].value == .string("1"))
        let reply = ActPath.reply(message, bench.rig.body(message), outcome, tsNs: 1)
        guard case .actResult(let body) = reply.body else { throw PressTestError.notResult }
        #expect(reply.agent == message.agent && body.actionId == "act_press00001")
        #expect(body.readback == nil && body.axError == nil)
        bench.noOtherEffects()
    }

    /// T1b (§ 14.1, M27): a button with no subrole (most buttons) is not secure and presses.
    @Test func aButtonWithNoSubrolePresses() throws {
        let bench = PressBench()
        bench.scene.pressIncrements()
        #expect(bench.backend.elements[bench.scene.target].subrole == nil)
        #expect(try bench.press().status == .verified)
    }

    // T2 (M14): the change shows only at the second read.
    @Test func aChangeSeenOnlyAtTheSecondReadIsVerified() throws {
        let bench = PressBench()
        let scene = bench.scene
        bench.beforeSnapshot = { k in
            if k == 2 { scene.backend.update(scene.counter) { $0.value = .string("1") } }
        }
        #expect(try bench.press().status == .verified)
        #expect(bench.snapshots == 3)
    }

    // T3
    static let effects: [(String, String, @Sendable (PressScene) -> Void)] = [
        ("rename", "AXButton", { s in s.backend.update(s.target) { $0.title = "Renamed" } }),
        ("checkbox", "AXCheckBox", { s in s.backend.update(s.target) { $0.value = .number(1) } }),
        ("disclosure", "AXDisclosureTriangle", { s in s.backend.update(s.target) { $0.expanded = true } }),
        ("new window", "AXButton", { s in s.backend.add(.init(role: "AXWindow", title: "Untitled")) }),
        ("sheet", "AXButton", { s in s.backend.add(.init(role: "AXSheet"), under: s.window) }),
        (
            "closes its window", "AXButton",
            { s in
                s.backend.remove(s.target)
                s.backend.remove(s.window)
            }
        ),
    ]

    @Test(arguments: effects.indices) func visibleEffectsAreVerified(_ at: Int) throws {
        let (name, role, effect) = Self.effects[at]
        let scene = PressScene(role: role)
        if role == "AXCheckBox" { scene.backend.update(scene.target) { $0.value = .number(0) } }
        if role == "AXDisclosureTriangle" { scene.backend.update(scene.target) { $0.expanded = false } }
        scene.backend.onPress = { _, _ in effect(scene) }
        let bench = PressBench(scene)
        #expect(try bench.press().status == .verified, "\(name)")
        bench.noOtherEffects()
    }

    // T4 (S2, M1, M10)
    @Test func aLyingSuccessIsNoEffect() throws {
        let bench = PressBench()
        let outcome = try bench.press()
        #expect(outcome.status == .failed && outcome.reason == .noEffect, "\(outcome.label)")
        #expect(bench.backend.presses.count == 1 && bench.snapshots == 4)
    }

    @Test func focusMovingOntoTheTargetIsStillNoEffect() throws {
        let scene = PressScene()
        scene.backend.appFocused = scene.extras[0]
        scene.backend.onPress = { fake, index in fake.appFocused = index }
        let outcome = try PressBench(scene).press()
        #expect(outcome.status == .failed && outcome.reason == .noEffect, "\(outcome.label)")
    }

    // T5 (S2, M11, M22, M23, M28): no change, and something unknown → unverifiable, never verified.
    static let unknowns: [(String, @Sendable (PressScene) -> Void)] = [
        ("sibling title throws after", { s in s.backend.inject(.throw, .title, at: s.extras[1]) }),
        ("window link errors after", { s in s.backend.linkFaults[s.target] = .throw }),
        ("target role times out after", { s in s.backend.inject(.timeout, .role, at: s.target) }),
        ("one sibling times out after", { s in s.backend.inject(.timeout, .role, at: s.counter) }),
        ("windows count unknown after", { s in s.backend.windowsFault = .throw }),
    ]

    @Test(arguments: unknowns.indices) func noChangeWithAnUnknownAfterReadIsUnverifiable(_ at: Int) throws {
        let (name, fault) = Self.unknowns[at]
        let scene = PressScene()
        scene.backend.onPress = { _, _ in fault(scene) }
        let outcome = try PressBench(scene).press()
        #expect(outcome.status == .unverifiable && outcome.reason == nil, "\(name): \(outcome.label)")
    }

    @Test func noChangeWithCappedNeighboursIsUnverifiable() throws {
        let outcome = try PressBench(PressScene(extras: 14)).press()
        #expect(outcome.status == .unverifiable, "\(outcome.label)")
    }

    /// T5: 200 seeded no-change cases with faults placed in S0–S3: never `verified`.
    @Test func noChangeIsNeverVerifiedWhateverFails() throws {
        var seed: UInt64 = 0x5EED_F057
        func next(_ bound: Int) -> Int {
            seed = seed &* 6_364_136_223_846_793_005 &+ 1_442_695_040_888_963_407
            return Int((seed >> 33) % UInt64(bound))
        }
        let attrs: [AXAttr] = [.role, .subrole, .title, .description, .value, .enabled, .selected, .expanded]
        let faults: [FakeAXBackend.Fault] = [.throw, .timeout]
        for case_ in 0..<200 {
            let bench = PressBench(PressScene(extras: next(12)))
            let scene = bench.scene
            var plan: [Int: (Int, AXAttr, FakeAXBackend.Fault, Int)] = [:]
            for k in 0..<4 where next(2) == 0 {
                let nodes = [scene.target, scene.counter, scene.window] + scene.extras
                plan[k] = (
                    nodes[next(nodes.count)], attrs[next(attrs.count)], faults[next(faults.count)], next(4)
                )
            }
            bench.beforeSnapshot = { k in
                bench.clearFaults()
                guard let (index, attr, fault, other) = plan[k] else { return }
                switch other {
                case 0: scene.backend.windowsFault = fault
                case 1: scene.backend.linkFaults[index] = fault
                default: scene.backend.inject(fault, attr, at: index)
                }
            }
            let outcome = try bench.press()
            #expect(outcome.status != .verified, "case \(case_): \(outcome.label)")
        }
    }

    // T6 (M3, M15, M16)
    @Test func cannotCompleteIsNeverRetried() throws {
        let bench = PressBench()
        bench.backend.pressCode = .cannotComplete
        let outcome = try bench.press()
        #expect(outcome.status == .unverifiable && bench.backend.presses.count == 1, "\(outcome.label)")
        let landed = PressBench()
        landed.backend.pressCode = .cannotComplete
        landed.scene.pressIncrements()
        #expect(try landed.press().status == .verified && landed.backend.presses.count == 1)
    }

    @Test(arguments: [PressCode.actionUnsupported, .notImplemented])
    func anUnsupportedPressFailsWithoutReadBack(_ code: PressCode) throws {
        let bench = PressBench()
        bench.backend.pressCode = code
        let outcome = try bench.press()
        #expect(outcome.status == .failed && outcome.reason == .unsupported)
        #expect(bench.backend.presses.count == 1)  // never retried; no read-back of a press that did nothing
    }

    /// F061 D9 (backlog F057 LOW-1): the element was gone after a press call that may have landed, so the
    /// answer is `unverifiable` (no automatic re-plan that could press again), never `refused/stale`.
    @Test func anInvalidElementAtThePressIsUnverifiable() throws {
        let bench = PressBench()
        bench.backend.pressCode = .invalidElement
        let outcome = try bench.press()
        #expect(outcome.status == .unverifiable && outcome.reason == nil && bench.snapshots == 1)
        #expect(outcome.actUs != nil && bench.backend.presses.count == 1)
    }

    @Test func anotherPressErrorIsAnAXError() throws {
        let bench = PressBench()
        bench.backend.pressCode = .other(-25_201)
        let outcome = try bench.press()
        #expect(outcome.status == .failed && outcome.reason == .axError && bench.snapshots == 1)
    }

    // T7 (pointer-click ladder, ADR 0071): any element offering AXPress is pressed (rung 1), except rows and
    // cells (their click is selection) and value-by-position controls, which are never pressed.
    @Test(arguments: ["AXPopUpButton", "AXMenuButton", "AXMenuItem", "AXStaticText", "AXImage", "AXGroup"])
    func anyElementOfferingAXPressIsPressed(_ role: String) throws {
        let scene = PressScene(role: role)
        scene.pressIncrements()
        let bench = PressBench(scene)
        let outcome = try bench.press()
        #expect(outcome.status == .verified && outcome.via == .press, "\(role): \(outcome.label)")
        #expect(bench.backend.presses == [scene.target])
    }

    @Test(arguments: ["AXRow", "AXCell", "AXSlider"])
    func rowsCellsAndSlidersAreNeverPressed(_ role: String) throws {
        let bench = PressBench(PressScene(role: role))
        let outcome = try bench.press()
        #expect(outcome.status == .failed && outcome.reason == .unsupported, "\(role): \(outcome.label)")
        #expect(bench.backend.presses.isEmpty)
    }

    /// § 14.6 (M31): window controls are never pressed.
    @Test(arguments: ["AXCloseButton", "AXFullScreenButton", "AXZoomButton", "AXMinimizeButton"])
    func windowControlsAreUnsupported(_ subrole: String) throws {
        let scene = PressScene()
        scene.backend.update(scene.target) { $0.subrole = subrole }
        let bench = PressBench(scene)
        let outcome = try bench.press()
        #expect(outcome.status == .failed && outcome.reason == .unsupported, "\(subrole)")
        #expect(bench.backend.presses.isEmpty)
    }

    static let refusals: [(String, ActStatus, ActReason, @Sendable (PressScene) -> Void)] = [
        ("disabled", .failed, .unsupported, { s in s.backend.update(s.target) { $0.enabled = false } }),
        ("enabled missing", .failed, .unsupported, { s in s.backend.update(s.target) { $0.enabled = nil } }),
        (
            "enabled not a bool", .failed, .unsupported,
            { s in s.backend.update(s.target) { $0.raw[.enabled] = .number(1) } }
        ),
        (
            "no AXPress", .failed, .unsupported,
            { s in s.backend.update(s.target) { $0.actions = ["AXShowMenu"] } }
        ),
        ("no actions", .failed, .unsupported, { s in s.backend.update(s.target) { $0.actions = nil } }),
        (
            "role changed", .refused, .stale,
            { s in s.backend.update(s.target) { $0.raw[.role] = .string("AXLink") } }
        ),
        (
            "now secure", .refused, .secureField,
            { s in s.backend.update(s.target) { $0.subrole = "AXSecureTextField" } }
        ),
        (
            "subrole times out", .refused, .secureField,
            { s in s.backend.inject(.timeout, .subrole, at: s.target) }
        ),
        ("subrole throws", .refused, .secureField, { s in s.backend.inject(.throw, .subrole, at: s.target) }),
        ("core read fails", .failed, .axError, { s in s.backend.inject(.throw, .enabled, at: s.target) }),
        ("gone before", .refused, .stale, { s in s.backend.invalid.insert(s.target) }),
    ]

    /// T7 (M7, M8, M9, M17, M24): S0 decides; each change lands between the ladder's walk and S0.
    @Test(arguments: refusals.indices) func prePressChecksRefuse(_ at: Int) throws {
        let (name, status, reason, change) = Self.refusals[at]
        let bench = PressBench()
        let scene = bench.scene
        bench.beforeSnapshot = { k in if k == 0 { change(scene) } }
        let outcome = try bench.press()
        #expect(outcome.status == status && outcome.reason == reason, "\(name): \(outcome.label)")
        #expect(bench.backend.presses.isEmpty)
        bench.noOtherEffects()
    }

    /// LOW-2: a button relabelled between row 14 and the press (Cancel → Delete) is stale and never pressed.
    @Test func aRelabelBeforeThePressIsStale() throws {
        let bench = PressBench(PressScene(title: "Cancel"))
        let scene = bench.scene
        bench.beforeSnapshot = { k in if k == 0 { scene.backend.update(scene.target) { $0.title = "Delete" } }
        }
        let outcome = try bench.press()
        #expect(outcome.status == .refused && outcome.reason == .stale, "\(outcome.label)")
        #expect(bench.backend.presses.isEmpty)
    }

    /// LOW-2: labels from description or help, and long labels, still match and press.
    @Test(arguments: ["description", "help", "long"]) func anUnchangedLabelPresses(_ kind: String) throws {
        let scene = PressScene(title: kind == "long" ? String(repeating: "Increment ", count: 30) : "")
        scene.backend.update(scene.target) { element in
            if kind == "description" { element.description = "Add one" }
            if kind == "help" { element.help = "Add one" }
        }
        scene.pressIncrements()
        let outcome = try PressBench(scene).press()
        #expect(outcome.status == .verified, "\(kind): \(outcome.label)")
    }

    /// LOW-3: window controls found by identifier or by a title-bar parent, even with no subrole.
    @Test(arguments: ["close-id", "zoom-id", "titlebar-subrole", "titlebar-id"])
    func windowControlsByIdentifierOrParentAreUnsupported(_ kind: String) throws {
        let scene = PressScene(title: "")
        scene.backend.update(scene.target) { $0.description = "close button" }
        switch kind {
        case "close-id": scene.backend.update(scene.target) { $0.axIdentifier = "_XCUI:CloseWindow" }
        case "zoom-id": scene.backend.update(scene.target) { $0.axIdentifier = "_XCUI:ZoomWindow" }
        case "titlebar-subrole": scene.backend.update(scene.group) { $0.subrole = "AXTitlebar" }
        default: scene.backend.update(scene.group) { $0.axIdentifier = "_NSTitlebarContainerView" }
        }
        let bench = PressBench(scene)
        let outcome = try bench.press()
        #expect(outcome.status == .failed && outcome.reason == .unsupported, "\(kind): \(outcome.label)")
        #expect(bench.backend.presses.isEmpty)
    }

    @Test func anotherOwnerIsWrongApp() throws {
        let bench = PressBench()
        bench.backend.owners[bench.scene.target] = 999
        let outcome = try bench.press()
        #expect(outcome.status == .refused && outcome.reason == .wrongApp && bench.backend.presses.isEmpty)
    }

    @Test func noPressBackendIsUnsupported() throws {
        let rig = ActRig()
        let outcome = rig.answer(try rig.act(.press, target: "fp_000000000000000a", focusFp: nil))
        #expect(outcome.status == .failed && outcome.reason == .unsupported)
    }

    // T8: the ladder runs first; the executor never starts.
    @Test func theLadderRefusesBeforeTheExecutor() throws {
        let label = PressBench()
        let target = try label.fingerprint(label.scene.target)
        label.backend.update(label.scene.target) { $0.title = "Decrement" }
        let outcome = label.rig.answer(try label.rig.act(.press, target: target, focusFp: nil))
        #expect(outcome.reason == .stale && label.snapshots == 0 && label.backend.presses.isEmpty)

        let secure = PressBench(PressScene(role: "AXSecureTextField", title: "Password"))
        #expect(try secure.press().reason == .secureField && secure.snapshots == 0)
    }

    // T9 (M18): twins by role and label in two groups; the act names the second.
    @Test func theResolvedNodeIsTheOnePressed() throws {
        let scene = PressScene()
        let other = scene.backend.add(.init(role: "AXGroup"), under: scene.window)
        let twin = scene.backend.add(
            .init(
                role: "AXButton", title: "Increment",
                frame: AXRect(x: 120, y: 400, width: 120, height: 32)),
            under: other)
        scene.backend.update(twin) { element in
            element.enabled = true
            element.actions = ["AXPress"]
        }
        scene.pressIncrements()
        let bench = PressBench(scene)
        #expect(try bench.fingerprint(twin) != (try bench.fingerprint(scene.target)))
        _ = try bench.press(twin)
        #expect(bench.backend.presses == [twin])
    }
}

enum PressTestError: Error {
    case notResult
}
