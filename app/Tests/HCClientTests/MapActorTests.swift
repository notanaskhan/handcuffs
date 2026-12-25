import Foundation
import HCAccess
import HCInput
import HCInputTestSupport
import HCProtocol
import Testing

@testable import HCClient

/// Live map actor and verifier (docs/engine/plan.md § 10.5-10.6) on fakes: no screen, no real input.
final class MapRig: @unchecked Sendable {
    let cu = CuRig()
    let ax = FakeMapAX()
    let clock = MapClock()
    let store: MapStore
    var version = 0

    init() {
        ax.add(10, role: "AXLink", title: "First result")
        ax.add(11, role: "AXButton", title: "Continue")
        ax.add(12, role: "AXSecureTextField", title: "Password", value: "hunter2")
        ax.add(13, role: "AXTextField", title: "Search", value: "")
        ax.controls = [10, 11, 12, 13]
        let ax = ax
        // the element at a point: the smallest listed element whose frame contains it
        ax.hit = { x, y in
            [10, 11, 12, 13].first { ax.frame($0)?.contains(x, y) == true }
        }
        let clock = clock
        store = MapStore(reader: mapReader(ax, clock), nowMs: { clock.now }, schedules: false)
        version = store.build(pid: CuRig.pid, text: nil, boxes: false)?.version ?? 0
    }

    var actor: MapActor {
        let input = CuInput(checks: cu.checks, ledger: cu.ledger)
        let reader = mapReader(ax, clock)
        let ax = ax
        let clock = clock
        return MapActor(
            input: input, store: store, ax: ax, verifier: MapVerifier(ax: ax, reader: reader),
            hitAt: { _, x, y in ax.elementAt(mn(1), x: x, y: y) }, nowMs: { clock.now })
    }

    func judgedNear(_ id: Int) -> String? { store.current(CuRig.pid)?.element(id)?.near }

    func id(_ label: String) -> Int {
        store.current(CuRig.pid)?.elements.first { $0.label == label }?.id ?? 0
    }

    func act(
        _ kind: String, _ label: String, role: String, expected: String = "page", text: String? = nil,
        sensitive: Bool = false, version: Int? = nil, elementId: Int? = nil
    ) throws -> MapActor.Done {
        let map: [String: Any] = [
            "map_version": version ?? self.version, "element_id": elementId ?? id(label), "kind": kind,
            "expected": expected,
            "judged": [
                "role": role, "label": label, "sensitive": sensitive,
                "near": judgedNear(elementId ?? id(label)) ?? NSNull(),
                "inferred": store.current(CuRig.pid)?.element(elementId ?? id(label))?.labelIsInferred
                    ?? false,
            ],
        ]
        let message = try cu.message("map_act", args: ["map": map, "text": text ?? NSNull()])
        guard case .input(let body) = message.body else { throw CancellationError() }
        switch cu.checks.run(message, body) {
        case .failure(let why): return MapActor.Done(status: .refused, reason: why, outcome: nil)
        case .success(let passed): return actor.run(passed, try #require(body.args.map))
        }
    }
}

@Suite struct MapActorTests {
    @Test func aClickMovesThenPressesAtTheCentreAndConfirmsTheNewPage() throws {
        let rig = MapRig()
        let ax = rig.ax
        let sink = rig.cu.sink
        let movesAtDown = Locked<Int?>(nil)
        sink.afterPost = { event in
            if event.down { movesAtDown.set(sink.motions.count) }
            if !event.down { ax.setURL("https://example.test/next") }
        }
        let done = try rig.act("click", "Continue", role: "AXButton")
        #expect(done.status == .done && done.outcome?.outcome == .confirmed)
        #expect(done.outcome?.effectSeen == .address && done.outcome?.routeUsed == .click)
        let events = sink.events
        #expect(events.map(\.down) == [true, false])
        #expect(events.map(\.clickState) == [1, 1])
        #expect(events.first?.location == InputPoint(x: 200, y: 555))
        #expect(movesAtDown.get() == 1)  // the move went first
        #expect(rig.cu.ledger.held.isEmpty)
    }

    @Test func theUsersInputWinsBeforeAnyEvent() throws {
        let rig = MapRig()
        rig.cu.userActive = true
        let first = try rig.act("click", "Continue", role: "AXButton")
        #expect(first.status == .refused && first.reason == .userActive)
        let late = MapRig()
        let cu = late.cu
        late.ax.readHook = { id in if id == 11 { cu.userActive = true } }  // the user moves while we look
        let done = try late.act("click", "Continue", role: "AXButton")
        #expect(done.status == .refused && done.reason == .userActive && done.outcome?.outcome == .blocked)
        #expect(late.cu.sink.events.isEmpty && late.cu.sink.motions.isEmpty)
    }

    @Test func aMovedTargetIsFollowedAndAMovingOneIsStale() throws {
        let rig = MapRig()
        rig.ax.setFrame(11, AXRect(x: 400, y: 600, width: 100, height: 20))  // re-rendered after the map
        let done = try rig.act("click", "Continue", role: "AXButton", expected: "any")
        #expect(rig.cu.sink.events.first?.location == InputPoint(x: 450, y: 610))
        #expect(done.status == .done)
        let moving = MapRig()
        let ax = moving.ax
        let step = Locked(0)
        ax.readHook = { id in
            guard id == 11 else { return }
            step.set(step.get() + 1)
            ax.setFrame(11, AXRect(x: 100 + Double(step.get()) * 10, y: 540, width: 200, height: 30))
        }
        let stale = try moving.act("click", "Continue", role: "AXButton")
        #expect(stale.status == .refused && stale.reason == .stale)
        #expect(moving.cu.sink.events.isEmpty)
    }

    @Test func anotherControlOverEveryPointIsCovered() throws {
        let rig = MapRig()
        rig.ax.add(
            50, role: "AXButton", title: "Accept cookies",
            frame: AXRect(x: 0, y: 500, width: 1200, height: 120))
        rig.ax.hit = { _, _ in 50 }
        let done = try rig.act("click", "Continue", role: "AXButton")
        #expect(done.status == .refused && done.reason == .covered && done.outcome?.outcome == .blocked)
        #expect(rig.cu.sink.events.isEmpty)
    }

    @Test func nothingChangingIsNoEffectAndAnUnexpectedChangeIsUncertain() throws {
        let rig = MapRig()
        let none = try rig.act("click", "Continue", role: "AXButton")
        #expect(
            none.status == .done && none.outcome?.outcome == .noEffect
                && none.outcome?.effectSeen == MapEffect.none)
        let other = MapRig()
        let ax = other.ax
        other.cu.sink.afterPost = { event in
            if !event.down {
                ax.add(
                    60, role: "AXButton", title: "Close", frame: AXRect(x: 500, y: 300, width: 40, height: 20)
                )
                ax.lock.withLock { ax.controls = [10, 11, 12, 13, 60] }
            }
        }
        let unsure = try other.act("click", "Continue", role: "AXButton", expected: "page")
        #expect(unsure.outcome?.outcome == .uncertain && unsure.outcome?.effectSeen == .dialog)
        let menu = try MapRig().act("click", "Continue", role: "AXButton", expected: "control")
        #expect(menu.outcome?.outcome == .noEffect)
    }

    @Test func aChangedOrUnknownTargetIsStaleAndADisabledOneBlocked() throws {
        let rig = MapRig()
        let wrongLabel = try rig.act("click", "Continue", role: "AXButton", elementId: rig.id("First result"))
        #expect(wrongLabel.reason == .stale)
        let oldVersion = try rig.act("click", "Continue", role: "AXButton", version: rig.version + 7)
        #expect(oldVersion.reason == .stale)
        let off = MapRig()
        off.ax.lock.withLock { off.ax.reads[11]?.enabled = false }
        _ = off.store.build(pid: CuRig.pid, text: nil, boxes: false)
        let disabled = try off.act(
            "click", "Continue", role: "AXButton", version: off.store.current(CuRig.pid)?.version)
        #expect(disabled.reason == .disabled && off.cu.sink.events.isEmpty)
    }

    @Test func typingWaitsForFocusThenSendsShortUnicodeChunksAndReadsBack() throws {
        let rig = MapRig()
        let ax = rig.ax
        let text = "Dubai 🛫 Marina towers"
        let typed = Locked<[UInt16]>([])
        rig.cu.sink.afterPost = { event in
            if event.input == .button(.left), !event.down { ax.setFocus(13) }
            if event.down, !event.text.isEmpty {
                typed.set(typed.get() + event.text)
                ax.setValue(13, String(decoding: typed.get(), as: UTF16.self))
            }
        }
        let done = try rig.act("type", "Search", role: "AXTextField", expected: "text", text: text)
        #expect(
            done.status == .done && done.outcome?.outcome == .confirmed && done.outcome?.effectSeen == .text)
        #expect(done.outcome?.routeUsed == .type)
        let chunks = rig.cu.sink.events.filter { $0.down && !$0.text.isEmpty }.map(\.text)
        #expect(chunks.allSatisfy { $0.count <= 16 } && chunks.count == 2)
        #expect(String(decoding: chunks.joined(), as: UTF16.self) == text)
        #expect(chunks.allSatisfy { String(utf16CodeUnits: $0, count: $0.count).unicodeScalars.count > 0 })
    }

    @Test func neverTypesWithoutFocusNorIntoAPasswordField() throws {
        let rig = MapRig()
        let noFocus = try rig.act("type", "Search", role: "AXTextField", expected: "text", text: "Dubai")
        #expect(noFocus.status == .failed && rig.cu.sink.events.filter { !$0.text.isEmpty }.isEmpty)
        let secret = MapRig()
        let denied = try secret.act(
            "type", "Password", role: "AXSecureTextField", expected: "text", text: "x", sensitive: true)
        #expect(denied.reason == .secureField && secret.cu.sink.events.isEmpty)
        let lineBreak = MapRig()
        lineBreak.ax.setFocus(13)
        let multi = try lineBreak.act("type", "Search", role: "AXTextField", expected: "text", text: "a\nb")
        #expect(multi.reason == .unsupported)
    }

    @Test func returnIsARealKeyOnTheFocusedField() throws {
        let rig = MapRig()
        rig.ax.setFocus(13)
        let ax = rig.ax
        rig.cu.sink.afterPost = { event in if !event.down { ax.setURL("https://example.test/search?q=dubai") }
        }
        let done = try rig.act("key", "Search", role: "AXTextField", expected: "search", text: "return")
        #expect(
            done.status == .done && done.outcome?.outcome == .confirmed && done.outcome?.routeUsed == .keys)
        let keys = rig.cu.sink.events.filter { $0.down }
        #expect(keys.count == 1 && keys[0].text.isEmpty)
        #expect(rig.cu.sink.motions.isEmpty)  // already focused: no click
    }

    @Test func chunksNeverSplitACharacter() {
        let flags = String(repeating: "🇦🇪", count: 5)  // 4 UTF-16 units each
        let chunks = MapActor.chunks(flags)
        #expect(chunks.map(\.count) == [16, 4])
        #expect(MapActor.chunks("e\u{301}" + String(repeating: "x", count: 15)).map(\.count) == [16, 1])
    }

    @Test func theFocusLandingOnTheClickedElementIsNoEffect() {
        let a = MapFacts(
            url: "u", title: "t", windows: 1, focused: mn(1), frame: nil, enabled: true, selected: nil,
            expanded: nil, label: "x", hasText: false, fingerprint: 1, count: 3, loading: false)
        var b = a
        b.focused = mn(11)
        #expect(MapVerifier.changes(a, b, target: mn(11)).isEmpty)
        #expect(MapVerifier.changes(a, b, target: mn(12)) == [.focus])
    }
}

final class Locked<T>: @unchecked Sendable {
    private let lock = NSLock()
    private var value: T
    init(_ value: T) { self.value = value }
    func get() -> T { lock.withLock { value } }
    func set(_ v: T) { lock.withLock { value = v } }
}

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
