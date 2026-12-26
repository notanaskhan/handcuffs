import Foundation
import HCAccess
import HCAccessTestSupport
import HCClient
import HCInput
import HCProtocol
import HCReach
import HCStop
import Testing

/// pointer-click (ADR 0071): the real-pointer click fallback for a tap AXPress can't serve. Fakes only: the
/// frame, window list, hit-test, pointer and posting are all synthetic; nothing reaches the OS.
final class PointerBench: @unchecked Sendable {
    final class State: @unchecked Sendable {
        let lock = NSLock()
        var windows: [WindowFacts]?
        var hitIndex: Int?
        var location: InputPoint? = InputPoint(x: 700, y: 700)
        var warps: [InputPoint] = []
        var msSinceMouse = 5000
        var displays = [Rect(x: 0, y: 0, w: 1440, h: 900)]
        var frameOverride: AXRect?
        /// The fake app's (or user's) reaction to each posted event, after the HID click moved the pointer.
        var react: (@Sendable (InputEvent) -> Void)?
    }

    let press: PressBench
    let state = State()
    static let point = InputPoint(x: 180, y: 156)

    init(role: String = "AXGroup", actions: [String] = [], groupRole: String = "AXGroup") {
        press = PressBench(PressScene(role: role, title: "YouTube", groupRole: groupRole))
        let backend = press.backend
        let target = press.scene.target
        let window = press.scene.window
        backend.update(target) { $0.actions = actions }
        state.hitIndex = target
        state.windows = [
            WindowFacts(
                ownerPID: ActRig.pid, onScreen: true, layer: 0, bounds: Rect(x: 100, y: 100, w: 800, h: 600),
                alpha: 1)
        ]
        let fake = press.rig.fake
        fake.frontmost = ActRig.pid
        press.rig.steps.note(
            pid: ActRig.pid, StepRecords.Entry(frontmostPID: ActRig.pid, bounds: fake.bounds), gen: 41)
        let state = state
        let shared = press.shared
        let rect: @Sendable (AXNode) -> AXRect? = { node in
            guard
                let index = shared.backend.elements.indices.first(where: { shared.backend.node($0) == node })
            else {
                return nil
            }
            if index == target, let over = state.lock.withLock({ state.frameOverride }) { return over }
            return shared.backend.elements[index].frame
        }
        fake.pointer = ActPointerIO(
            frame: rect,
            windowFrame: { _ in rect(shared.backend.node(window)) },
            displays: { state.lock.withLock { state.displays } },
            windowStack: { state.lock.withLock { state.windows } },
            hit: { _, _ in state.lock.withLock { state.hitIndex }.map { shared.backend.node($0) } },
            parent: { node in try? shared.backend.linked(node, .parent) },
            inert: { node in
                let backend = shared.backend
                guard let index = backend.elements.indices.first(where: { backend.node($0) == node }) else {
                    return false
                }
                let element = backend.elements[index]
                return PointerAim.inert(role: element.role, actions: element.actions ?? [])
            },
            location: { state.lock.withLock { state.location } },
            warp: { point in
                state.lock.withLock {
                    state.warps.append(point)
                    state.location = point
                }
                return true
            },
            msSinceUserMouse: { state.lock.withLock { state.msSinceMouse } },
            own: [ActRig.ownPid])
        press.rig.sink.afterPost = { event in  // a HID click moves the real pointer to its point
            let react = state.lock.withLock {
                state.location = event.location
                return state.react
            }
            react?(event)
        }
    }

    var rig: ActRig { press.rig }
    var events: [InputEvent] { rig.sink.events }

    /// The app reacts to the click: its focus moves (what the re-observe sees).
    func appReacts() {
        let fake = rig.fake
        let counter = press.backend.node(press.scene.counter)
        state.lock.withLock {
            state.react = { event in
                if !event.down { fake.lock.withLock { fake.focus = .element(counter, owner: ActRig.pid) } }
            }
        }
    }

    func tap() throws -> ActExecutor.Outcome { try press.press() }

    var clicked: Bool {
        let got = events
        return got.count == 2 && got.allSatisfy { $0.input == .button(.left) } && got[0].down && !got[1].down
    }
}

extension ActRig {
    static let ownPid: Int32 = 777
}

@Suite(.serialized) struct PointerClickTests {
    @Test func aTapOnAGroupClicksItsVisibleCentreThroughTheLedger() throws {
        let bench = PointerBench()
        bench.appReacts()
        let outcome = try bench.tap()
        #expect(outcome.status == .verified && outcome.via == .pointer, "\(outcome.label)")  // a web div
        #expect(bench.clicked)
        #expect(bench.events.allSatisfy { $0.location == PointerBench.point && $0.pid == ActRig.pid })
        #expect(bench.rig.ledger.held.isEmpty)
        #expect(bench.press.backend.presses.isEmpty)
        #expect(bench.state.warps == [InputPoint(x: 700, y: 700)])  // the user's pointer is put back
    }

    @Test func noVisibleChangeIsUnverifiableNeverNothingHappened() throws {
        let bench = PointerBench()
        let outcome = try bench.tap()
        #expect(outcome.status == .unverifiable && outcome.reason == nil)
        #expect(bench.clicked)
    }

    @Test func aButtonWithoutAXPressIsClicked() throws {
        let bench = PointerBench(role: "AXButton", actions: ["AXShowMenu"])
        bench.appReacts()
        #expect(try bench.tap().status == .verified)
        #expect(bench.clicked && bench.press.backend.presses.isEmpty)
    }

    @Test func aPressTheAppDoesNotSupportFallsBackToOneClick() throws {
        let bench = PointerBench(role: "AXButton", actions: ["AXPress"])
        bench.press.backend.pressCode = .actionUnsupported  // an Electron button
        bench.appReacts()
        let outcome = try bench.tap()
        #expect(outcome.status == .verified && outcome.via == .pointer)
        #expect(bench.press.backend.presses.count == 1 && bench.clicked)
    }

    /// Engine R3 item 4 (plan § 2): a web button that offers AXPress is clicked for real; AXPress is never sent.
    @Test func aWebButtonIsClickedNeverAXPressed() throws {
        let bench = PointerBench(role: "AXButton", actions: ["AXPress"], groupRole: "AXWebArea")
        bench.press.scene.pressIncrements()
        bench.appReacts()
        let outcome = try bench.tap()
        #expect(outcome.status == .verified && outcome.via == .pointer, "\(outcome.label)")
        #expect(bench.clicked && bench.press.backend.presses.isEmpty)
    }

    @Test func aPressThatWorkedIsNeverFollowedByAClick() throws {
        let bench = PointerBench(role: "AXButton", actions: ["AXPress"])
        bench.press.scene.pressIncrements()
        #expect(try bench.tap().status == .verified)
        #expect(bench.events.isEmpty)
    }

    @Test func withoutAPointerSeamTheTapStaysUnsupported() throws {
        let bench = PointerBench()
        bench.rig.fake.pointer = .unavailable
        let outcome = try bench.tap()
        #expect(outcome.status == .failed && outcome.reason == .unsupported)
        #expect(bench.rig.sink.attempts == 0)
    }

    @Test func anAppNotInFrontIsNeverClicked() throws {
        let bench = PointerBench()
        bench.rig.fake.frontmost = ActRig.otherPid
        bench.rig.steps.note(
            pid: ActRig.pid, StepRecords.Entry(frontmostPID: ActRig.otherPid, bounds: bench.rig.fake.bounds),
            gen: 41)
        let outcome = try bench.tap()
        #expect(outcome.status == .failed && outcome.reason == .unsupported)
        #expect(bench.rig.sink.attempts == 0)
    }

    @Test func anotherWindowOnTopRefusesTheClick() throws {
        for (owner, layer) in [(Int32(999), 0), (ActRig.ownPid, 26), (ActRig.ownPid, 3), (Int32(999), 101)] {
            let bench = PointerBench()
            bench.state.windows?.insert(
                WindowFacts(
                    ownerPID: owner, onScreen: true, layer: layer, bounds: Rect(x: 150, y: 130, w: 80, h: 60),
                    alpha: 1), at: 0)
            let outcome = try bench.tap()
            #expect(outcome.status == .failed && outcome.reason == .unsupported, "\(owner) \(layer)")
            #expect(bench.rig.sink.attempts == 0)
        }
    }

    @Test func ourOwnCharacterCursorIsLookedThrough() throws {
        let bench = PointerBench()
        bench.state.windows?.insert(
            WindowFacts(
                ownerPID: ActRig.ownPid, onScreen: true, layer: 25,
                bounds: Rect(x: 150, y: 130, w: 72, h: 72),
                alpha: 1), at: 0)
        _ = try bench.tap()
        #expect(bench.clicked)
    }

    @Test func noWindowListOrNoWindowUnderThePointRefuses() throws {
        for windows in [nil, [WindowFacts]()] {
            let bench = PointerBench()
            bench.state.windows = windows
            #expect(try bench.tap().reason == .unsupported)
            #expect(bench.rig.sink.attempts == 0)
        }
    }

    @Test func theHitTestMustBeTheTargetOrWithinIt() throws {
        let other = PointerBench()
        other.state.hitIndex = other.press.scene.counter
        #expect(try other.tap().reason == .unsupported)
        #expect(other.rig.sink.attempts == 0)
        let none = PointerBench()
        none.state.hitIndex = nil
        #expect(try none.tap().reason == .unsupported)
        let inside = PointerBench()
        let child = inside.press.backend.add(
            .init(role: "AXImage", frame: AXRect(x: 150, y: 140, width: 40, height: 30)),
            under: inside.press.scene.target)
        inside.state.hitIndex = child
        _ = try inside.tap()
        #expect(inside.clicked)
        // security pass HIGH: never the target's container, never a control nested in it
        let parent = PointerBench()
        parent.state.hitIndex = parent.press.scene.group
        #expect(try parent.tap().reason == .unsupported)
        #expect(parent.rig.sink.attempts == 0)
        for (role, actions) in [("AXButton", [String]()), ("AXGroup", ["AXPress"]), ("AXLink", [])] {
            let nested = PointerBench()
            let buy = nested.press.backend.add(
                .init(role: role, title: "Buy now", frame: AXRect(x: 150, y: 140, width: 60, height: 30)),
                under: nested.press.scene.target)
            nested.press.backend.update(buy) { $0.actions = actions }
            let text = nested.press.backend.add(
                .init(
                    role: "AXStaticText", value: .string("Buy"),
                    frame: AXRect(x: 160, y: 150, width: 20, height: 10)),
                under: buy)
            nested.state.hitIndex = text
            #expect(try nested.tap().reason == .unsupported, "\(role) \(actions)")
            #expect(nested.rig.sink.attempts == 0)
        }
    }

    @Test func aPressThatMayHaveLandedIsNeverFollowedByAClick() throws {
        let bench = PointerBench(role: "AXButton", actions: ["AXPress"])  // success, nothing seen in 55 ms
        let outcome = try bench.tap()
        #expect(outcome.status == .failed && outcome.reason == .noEffect)
        #expect(bench.press.backend.presses.count == 1 && bench.rig.sink.attempts == 0)
    }

    @Test func containersAreNeverClicked() throws {
        for role in ["AXList", "AXTable", "AXToolbar", "AXTabGroup"] {
            let bench = PointerBench(role: role)
            #expect(try bench.tap().reason == .unsupported, "\(role)")
            #expect(bench.rig.sink.attempts == 0)
        }
    }

    @Test func aWindowThatArrivesWhileWaitingForTheUserRefusesStale() throws {
        let bench = PointerBench()
        bench.state.msSinceMouse = 10
        let state = bench.state
        bench.rig.fake.hooks["sleep"] = {
            state.lock.withLock {
                state.msSinceMouse = 5000
                state.windows?.insert(
                    WindowFacts(
                        ownerPID: 999, onScreen: true, layer: 0, bounds: Rect(x: 0, y: 0, w: 400, h: 400),
                        alpha: 1), at: 0)
            }
        }
        let outcome = try bench.tap()
        #expect(outcome.status == .refused && outcome.reason == .stale)
        #expect(bench.rig.sink.attempts == 0)
    }

    @Test func hiddenZeroSizeOrOffscreenFramesAreNeverClicked() throws {
        let frames = [
            AXRect(x: 120, y: 140, width: 0, height: 32), AXRect(x: 2000, y: 2000, width: 50, height: 50),
            AXRect(x: .nan, y: 140, width: 50, height: 50), AXRect(x: 950, y: 140, width: 40, height: 20),
        ]
        for frame in frames {
            let bench = PointerBench()
            bench.state.lock.withLock { bench.state.frameOverride = frame }
            #expect(try bench.tap().reason == .unsupported, "\(frame)")
            #expect(bench.rig.sink.attempts == 0)
        }
    }

    @Test func theClickPointIsTheCentreOfTheVisiblePart() {
        let point = PointerAim.point(
            element: AXRect(x: 50, y: 150, width: 100, height: 40),
            window: AXRect(x: 100, y: 100, width: 800, height: 600),
            displays: [Rect(x: 0, y: 0, w: 1440, h: 900)])
        #expect(point == InputPoint(x: 125, y: 170))
    }

    @Test func aUserMovingTheMouseIsNeverFought() throws {
        let bench = PointerBench()
        bench.state.msSinceMouse = 10
        let outcome = try bench.tap()
        #expect(outcome.status == .refused && outcome.reason == .busy)
        #expect(bench.rig.sink.attempts == 0)
    }

    @Test func aUserHoldingAKeyIsNeverFought() throws {
        let bench = PointerBench()
        bench.rig.fake.inputDownReads = 10_000
        #expect(try bench.tap().reason == .busy)
        #expect(bench.rig.sink.attempts == 0)
    }

    @Test func secureEventInputRefuses() throws {
        let bench = PointerBench()
        bench.rig.fake.secureInput = true
        let outcome = try bench.tap()
        #expect(outcome.status == .refused && outcome.reason == .secureField)
        #expect(bench.rig.sink.attempts == 0)
    }

    @Test func anExpiredTicketRefusesAtTheGate() throws {
        let bench = PointerBench()
        bench.state.msSinceMouse = 10
        bench.rig.fake.hooks["sleep"] = { bench.state.lock.withLock { bench.state.msSinceMouse = 5000 } }
        let act = try bench.press.act()
        bench.rig.fake.lock.withLock { bench.rig.fake.now += 990_000_000 }
        let outcome = bench.rig.answer(act)
        #expect(outcome.status == .refused && outcome.reason == .expired)
        #expect(bench.rig.sink.attempts == 0)
    }

    @Test func disabledSecureAndValueSettingTargetsAreNeverClicked() throws {
        let disabled = PointerBench()
        disabled.press.backend.update(disabled.press.scene.target) { $0.enabled = false }
        #expect(try disabled.tap().reason == .unsupported)
        #expect(disabled.rig.sink.attempts == 0)
        let secure = PointerBench()
        secure.press.backend.update(secure.press.scene.target) { $0.subrole = "AXSecureTextField" }
        #expect(try secure.tap().status != .verified)
        #expect(secure.rig.sink.attempts == 0)
        for role in ["AXSlider", "AXScrollBar", "AXWebArea"] {
            let bench = PointerBench(role: role)
            #expect(try bench.tap().reason == .unsupported, "\(role)")
            #expect(bench.rig.sink.attempts == 0)
        }
    }

    @Test func aStopWhileTheButtonIsDownReleasesItAndNeverSaysNothingHappened() throws {
        let bench = PointerBench()
        let rig = bench.rig
        let tripped = Box(false)
        rig.fake.hooks["sleep"] = {
            guard !tripped.get, !rig.sink.events.isEmpty else { return }
            tripped.update { $0 = true }
            _ = rig.latch.trigger(reason: .manual)
            rig.ledger.releaseAll()
        }
        let outcome = try bench.tap()
        #expect(outcome.status == .unverifiable)
        #expect(bench.clicked)
        #expect(rig.ledger.held.isEmpty)
    }

    @Test func aUserWhoMovedThePointerKeepsIt() throws {
        let bench = PointerBench()
        let state = bench.state
        state.lock.withLock {
            state.react = { event in
                if !event.down { state.lock.withLock { state.location = InputPoint(x: 5, y: 5) } }
            }
        }
        _ = try bench.tap()
        #expect(bench.clicked && bench.state.warps.isEmpty)
    }

    @Test func aFailedUpEndsLive() throws {
        let bench = PointerBench()
        bench.rig.sink.fail(.init(.button(.left), down: false), times: 2)
        let outcome = try bench.tap()
        #expect(outcome.status == .failed && outcome.reason == .axError)
        #expect(bench.rig.endedLive == 1)
    }
}
