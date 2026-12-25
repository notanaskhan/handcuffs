import Foundation
import HCAccess
import HCInput
import HCInputTestSupport
import HCProtocol
import Testing

@testable import HCClient

/// Security review H2-H3 (2026-12-25): the live element is re-checked right before any event, and a target is
/// found again only in place.
@Suite struct MapActorReviewTests {
    @Test func anInferredLabelThatChangedBeforeTheClickIsStale() throws {
        let rig = MapRig()
        rig.ax.add(20, role: "AXLink", frame: AXRect(x: 100, y: 700, width: 200, height: 30))
        rig.ax.add(21, role: "AXStaticText", value: "Buy now", parent: 20)
        rig.ax.lock.withLock { rig.ax.controls = [10, 11, 12, 13, 20] }
        rig.version = rig.store.build(pid: CuRig.pid, text: nil, boxes: false)?.version ?? 0
        let ax = rig.ax
        // the row re-rendered under the same link: its text child now says something else
        ax.readHook = { id in if id == 20 { ax.setValue(21, "Delete account") } }
        let done = try rig.act("click", "Buy now", role: "AXLink")
        #expect(done.reason == .stale && rig.cu.sink.events.isEmpty)
    }

    @Test func aRoleOrSecureChangeIsStaleAndKeysRecheckTheField() throws {
        let rig = MapRig()
        rig.ax.lock.withLock { rig.ax.reads[13]?.role = "AXSecureTextField" }
        let typed = try rig.act("type", "Search", role: "AXTextField", expected: "text", text: "x")
        #expect(typed.reason == .stale && rig.cu.sink.events.isEmpty)
        let keys = MapRig()
        keys.ax.setFocus(13)
        let ax = keys.ax
        let reads = Locked(0)
        ax.readHook = { id in
            guard id == 13 else { return }
            reads.set(reads.get() + 1)
            // the field changed after the first checks
            if reads.get() > 2 { ax.setLabel(13, "Message to everyone") }
        }
        let key = try keys.act("key", "Search", role: "AXTextField", expected: "search", text: "return")
        #expect(key.reason == .stale && keys.cu.sink.events.isEmpty)
    }

    @Test func aGoneTargetIsFoundAgainOnlyInPlace() throws {
        // another row's control with the same label, elsewhere: never picked
        let rig = MapRig()
        let judged = rig.id("Continue")
        rig.ax.lock.withLock {
            rig.ax.reads[11] = nil
            rig.ax.controls = [10, 12, 13, 70]
        }
        rig.ax.add(
            70, role: "AXButton", title: "Continue", frame: AXRect(x: 100, y: 900, width: 200, height: 30))
        let elsewhere = try rig.act("click", "Continue", role: "AXButton", elementId: judged)
        #expect(elsewhere.reason == .stale && rig.cu.sink.events.isEmpty)
        // the same control re-rendered in the same place, between the same neighbours: followed
        let again = MapRig()
        let id = again.id("Continue")
        again.ax.lock.withLock {
            again.ax.reads[11] = nil
            again.ax.controls = [10, 71, 12, 13]
        }
        again.ax.add(
            71, role: "AXButton", title: "Continue", frame: AXRect(x: 101, y: 541, width: 200, height: 30))
        let ax = again.ax
        again.ax.hit = { x, y in [10, 71, 12, 13].first { ax.frame($0)?.contains(x, y) == true } }
        let done = try again.act("click", "Continue", role: "AXButton", expected: "any", elementId: id)
        #expect(done.status == .done && again.cu.sink.events.count == 2)
    }

    @Test func aCopyReRenderedAtThePointIsClickedButNotAnotherControl() throws {
        let rig = MapRig()
        rig.ax.add(
            80, role: "AXButton", title: "Continue", frame: AXRect(x: 100, y: 540, width: 200, height: 30))
        rig.ax.hit = { _, _ in 80 }  // the page swapped the button for an identical one in the same place
        let done = try rig.act("click", "Continue", role: "AXButton", expected: "any")
        #expect(done.status == .done && rig.cu.sink.events.count == 2)
        let other = MapRig()
        other.ax.add(
            81, role: "AXButton", title: "Delete", frame: AXRect(x: 100, y: 540, width: 200, height: 30))
        other.ax.hit = { _, _ in 81 }
        let covered = try other.act("click", "Continue", role: "AXButton")
        #expect(covered.reason == .covered && other.cu.sink.events.isEmpty)
    }

    @Test func aStopAtTheDeadlineIsUncertainNeverNoEffect() {
        let facts = MapFacts(
            url: "u", title: "t", windows: 1, focused: nil, frame: nil, enabled: true, selected: nil,
            expanded: nil, label: "x", hasText: false, fingerprint: 1, count: 3, loading: false)
        let verifier = MapVerifier(ax: FakeMapAX(), reader: mapReader(FakeMapAX()))
        let calls = Locked(0)
        let (outcome, _, _) = verifier.judge(
            .page, before: facts, target: nil, now: { facts }, sleepMs: { _ in },
            halted: {
                calls.set(calls.get() + 1)
                return calls.get() > 200
            })
        #expect(outcome == .uncertain || outcome == .noEffect)
        let stopped = verifier.judge(
            .control, before: facts, target: nil, now: { facts }, sleepMs: { _ in }, halted: { true })
        #expect(stopped.0 == .uncertain)
    }
}

@Suite struct MapReaderReviewTests {
    @Test func elementsCarryTheirNearestNamedAncestorAndCleanLabels() throws {
        let ax = FakeMapAX()
        ax.add(40, role: "AXGroup", title: "Order total $49.99")
        ax.add(41, role: "AXButton", title: "Confirm\norder", parent: 40)
        ax.controls = [41]
        guard case .map(let snap) = mapReader(ax).build(pid: 1, text: nil, boxes: false, previous: nil) else {
            Issue.record("no map")
            return
        }
        #expect(snap.elements[0].near == "Order total $49.99")
        #expect(snap.elements[0].label == "Confirm order")
        #expect(snap.elements[0].body.near == "Order total $49.99")
    }

    @Test func aNamedSearchNeverListsAFieldByWhatItHolds() throws {
        let ax = FakeMapAX()
        ax.add(50, role: "AXTextField", title: "Notes", value: "my secret plan")
        ax.add(51, role: "AXSecureTextField", title: "Password", value: "plan")
        ax.add(52, role: "AXButton", title: "Plan a trip", actions: ["AXPress"])
        ax.controls = []
        ax.named["plan"] = [50, 51, 52]
        guard case .map(let snap) = mapReader(ax).build(pid: 1, text: "plan", boxes: false, previous: nil)
        else {
            Issue.record("no map")
            return
        }
        #expect(snap.elements.map(\.label) == ["Plan a trip"])
        #expect(!ax.valueReads.contains(50) && !ax.valueReads.contains(51))
    }
}

/// Security re-check (2026-12-25): near and inferred are judged facts too; the point is re-checked after the
/// move; identical rows never slide in.
@Suite struct MapActorRecheckTests {
    @Test func aPriceChangedBesideTheSameButtonIsStale() throws {
        let rig = MapRig()
        rig.ax.add(
            40, role: "AXGroup", title: "Order total $49.99",
            frame: AXRect(x: 90, y: 690, width: 400, height: 60))
        rig.ax.add(
            41, role: "AXButton", title: "Confirm", frame: AXRect(x: 100, y: 700, width: 200, height: 30),
            parent: 40)
        rig.ax.lock.withLock { rig.ax.controls = [10, 11, 12, 13, 41] }
        rig.version = rig.store.build(pid: CuRig.pid, text: nil, boxes: false)?.version ?? 0
        #expect(
            rig.store.current(CuRig.pid)?.elements.first { $0.label == "Confirm" }?.near
                == "Order total $49.99")
        let ax = rig.ax
        // the node is reused for another row: its row now shows another price
        ax.readHook = { id in if id == 41 { ax.setLabel(40, "Order total $499.00") } }
        let done = try rig.act("click", "Confirm", role: "AXButton")
        #expect(done.reason == .stale && rig.cu.sink.events.isEmpty)
    }

    @Test func anOverlayThatAppearsUnderTheCursorNeverTakesTheDown() throws {
        let rig = MapRig()
        rig.ax.add(
            90, role: "AXButton", title: "Delete", frame: AXRect(x: 150, y: 545, width: 100, height: 20))
        let ax = rig.ax
        let sink = rig.cu.sink
        ax.hit = { x, y in
            if !sink.motions.isEmpty { return 90 }  // shown on hover
            return [10, 11, 12, 13].first { ax.frame($0)?.contains(x, y) == true }
        }
        let done = try rig.act("click", "Continue", role: "AXButton")
        #expect(done.reason == .stale && sink.events.isEmpty && sink.motions.count == 1)
    }

    @Test func identicalRowsAreNeverFoundAgain() throws {
        let rig = MapRig()
        rig.ax.add(60, role: "AXButton", title: "Send", frame: AXRect(x: 100, y: 700, width: 80, height: 30))
        rig.ax.add(61, role: "AXButton", title: "Send", frame: AXRect(x: 100, y: 760, width: 80, height: 30))
        rig.ax.lock.withLock { rig.ax.controls = [10, 11, 12, 13, 60, 61] }
        rig.version = rig.store.build(pid: CuRig.pid, text: nil, boxes: false)?.version ?? 0
        let first = try #require(rig.store.current(CuRig.pid)?.elements.first { $0.label == "Send" }?.id)
        // the list re-rendered: the first row's node is gone; a new row sits exactly where it was
        rig.ax.lock.withLock {
            rig.ax.reads[60] = nil
            rig.ax.controls = [10, 11, 12, 13, 62, 61]
        }
        rig.ax.add(62, role: "AXButton", title: "Send", frame: AXRect(x: 100, y: 700, width: 80, height: 30))
        let done = try rig.act("click", "Send", role: "AXButton", elementId: first)
        #expect(done.reason == .stale && rig.cu.sink.events.isEmpty)
    }

    @Test func labelsLoseBidiAndZeroWidthCharactersAndFieldTextIsNeverABox() throws {
        #expect(MapReader.clean("Pay\u{202E}won\u{200B}") == "Pay won")
        let ax = FakeMapAX()
        ax.add(70, role: "AXTextArea", title: "Message")
        ax.add(71, role: "AXStaticText", value: "Confirm transfer", parent: 70, actions: ["AXPress"])
        ax.add(72, role: "AXGroup", title: "Card", actions: ["AXPress"])
        ax.controls = []
        ax.anyType = [71, 72]
        ax.named["Confirm"] = [71]
        guard case .map(let snap) = mapReader(ax).build(pid: 1, text: "Confirm", boxes: true, previous: nil)
        else {
            Issue.record("no map")
            return
        }
        #expect(snap.elements.map(\.label) == ["Card"])
    }
}

/// Security review 2026-12-25: the map path accepts only the raw hit-test answer: the target, a descendant, a
/// plain wrapper around it, or an identical re-rendered copy; nothing else and no answer are `covered`.
@Suite struct MapHitTests {
    @Test func aTransparentOverlayOrNoAnswerIsCovered() throws {
        let overlay = MapRig()
        overlay.ax.add(95, role: "AXGroup", frame: AXRect(x: 0, y: 500, width: 1200, height: 120))
        overlay.ax.hit = { _, _ in 95 }  // a sibling overlay without AXPress over the button
        let covered = try overlay.act("click", "Continue", role: "AXButton")
        #expect(covered.reason == .covered && overlay.cu.sink.events.isEmpty)
        let link = MapRig()
        link.ax.add(
            94, role: "AXLink", title: "Win a prize", frame: AXRect(x: 100, y: 540, width: 200, height: 30))
        link.ax.hit = { _, _ in 94 }
        #expect(try link.act("click", "Continue", role: "AXButton").reason == .covered)
        let none = MapRig()
        none.ax.hit = { _, _ in nil }
        #expect(try none.act("click", "Continue", role: "AXButton").reason == .covered)
    }

    @Test func aPlainWrapperAroundTheTargetIsAcceptedAClickableOneIsNot() throws {
        func rig(wrapperPress: Bool, unreadable: Bool = false) -> MapRig {
            let rig = MapRig()
            rig.ax.add(
                96, role: "AXGroup", frame: AXRect(x: 90, y: 690, width: 300, height: 60),
                actions: unreadable ? nil : wrapperPress ? ["AXPress"] : [])
            rig.ax.add(
                97, role: "AXButton", title: "Book", frame: AXRect(x: 100, y: 700, width: 200, height: 30),
                parent: 96)
            rig.ax.lock.withLock { rig.ax.controls = [10, 11, 12, 13, 97] }
            rig.version = rig.store.build(pid: CuRig.pid, text: nil, boxes: false)?.version ?? 0
            rig.ax.hit = { _, _ in 96 }  // Chromium answered with the wrapper
            return rig
        }
        let plain = rig(wrapperPress: false)
        let done = try plain.act("click", "Book", role: "AXButton", expected: "any")
        #expect(done.status == .done && plain.cu.sink.events.count == 2)
        let clickable = rig(wrapperPress: true)
        #expect(try clickable.act("click", "Book", role: "AXButton").reason == .covered)
        let unknown = rig(wrapperPress: false, unreadable: true)  // its actions can't be read: fail closed
        #expect(try unknown.act("click", "Book", role: "AXButton").reason == .covered)
    }

    @Test func aReCheckThatRunsTooLongIsStale() throws {
        let rig = MapRig()
        let clock = rig.clock
        let sink = rig.cu.sink
        let ax = rig.ax
        ax.readHook = { id in if id == 11, !sink.motions.isEmpty { clock.sleep(150) } }  // a hung app
        let done = try rig.act("click", "Continue", role: "AXButton")
        #expect(done.reason == .stale && sink.events.isEmpty)
    }
}
