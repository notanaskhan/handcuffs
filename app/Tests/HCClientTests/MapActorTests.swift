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
            hitAt: { _, x, y in ax.elementAt(x: x, y: y) }, nowMs: { clock.now })
    }

    func judgedNear(_ id: Int) -> String? { store.current(CuRig.pid)?.element(id)?.near }
    func inferred(_ id: Int) -> Bool { store.current(CuRig.pid)?.element(id)?.labelIsInferred ?? false }

    func id(_ label: String) -> Int {
        store.current(CuRig.pid)?.elements.first { $0.label == label }?.id ?? 0
    }

    func act(
        _ kind: String, _ label: String, role: String, expected: String = "page", text: String? = nil,
        sensitive: Bool = false, version: Int? = nil, elementId: Int? = nil,
        drop: (id: Int, role: String, label: String)? = nil
    ) throws -> MapActor.Done {
        let dropped: Any =
            drop.map { d in
                [
                    "element_id": d.id,
                    "judged": [
                        "role": d.role, "label": d.label, "sensitive": false, "inferred": false,
                        "near": judgedNear(d.id).map { $0 as Any } ?? NSNull(),
                    ],
                ] as [String: Any]
            } ?? NSNull()
        let map: [String: Any] = [
            "drop": dropped,
            "map_version": version ?? self.version, "element_id": elementId ?? id(label), "kind": kind,
            "expected": expected,
            "judged": [
                "role": role, "label": label, "sensitive": sensitive,
                "near": judgedNear(elementId ?? id(label)).map { $0 as Any } ?? NSNull(),
                "inferred": inferred(elementId ?? id(label)),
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

    @Test func aLinkWrappedOverTwoLinesIsClickedOnItsOwnText() throws {
        let rig = MapRig()
        let ax = rig.ax
        ax.add(60, role: "AXGroup", frame: AXRect(x: 100, y: 700, width: 600, height: 40))
        ax.add(
            70, role: "AXLink", title: "A long title", frame: AXRect(x: 100, y: 700, width: 600, height: 40),
            parent: 60)
        // the first line's text runs from 100 to 400, the second from 100 to 200: the box centre is a gap
        ax.add(
            71, role: "AXStaticText", frame: AXRect(x: 100, y: 700, width: 300, height: 20),
            value: "A long title", parent: 70)
        ax.controls = [10, 11, 12, 13, 70]
        ax.hit = { x, y in
            if y < 720, x < 400 { return 71 }
            if y >= 720, x < 200 { return 71 }
            return x >= 100 && x <= 700 && y >= 700 && y <= 740 ? 60 : nil
        }
        rig.version = rig.store.build(pid: CuRig.pid, text: nil, boxes: false)?.version ?? 0
        rig.cu.sink.afterPost = { event in if !event.down { ax.setURL("https://example.test/story") } }
        let done = try rig.act("click", "A long title", role: "AXLink")
        #expect(done.status == .done)
        let at = try #require(rig.cu.sink.events.first?.location)
        #expect(ax.hit(at.x, at.y) == 71)  // never the wrapper between the lines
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

    // 2026-12-25: another app's window that takes the click on top is `covered`; no window there is `stale`
    @Test func anotherAppsWindowOnTopIsCoveredAndNoWindowStale() throws {
        let rig = MapRig()
        rig.cu.under = CuApp(pid: 7, bundleID: "com.other", name: "Other")
        #expect(try rig.act("click", "Continue", role: "AXButton").reason == .covered)
        rig.cu.under = nil
        #expect(try rig.act("click", "Continue", role: "AXButton").reason == .stale)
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

    /// 2026-12-26 (editing): a click into a text field or editor that focuses it or moves its caret is its
    /// effect (the next keys go there); a button's focus still isn't.
    @Test func aTextTargetFocusedOrItsCaretMovedIsTheFocusEffect() {
        var a = MapFacts(
            url: "u", title: "t", windows: 1, focused: mn(1), frame: nil, enabled: true, selected: nil,
            expanded: nil, label: "x", hasText: false, fingerprint: 1, count: 3, loading: false)
        a.editable = true
        a.caret = "0,0/12"
        var b = a
        b.focused = mn(11)
        #expect(MapVerifier.changes(a, b, target: mn(11)) == [.focus])
        var c = a
        c.caret = "12,0/12"
        #expect(MapVerifier.changes(a, c, target: mn(11)) == [.focus])
        #expect(MapVerifier.confirms(.any, MapVerifier.changes(a, c, target: mn(11))) == .focus)
        #expect(MapVerifier.changes(a, a, target: mn(11)).isEmpty)
    }
}

final class Locked<T>: @unchecked Sendable {
    private let lock = NSLock()
    private var value: T
    init(_ value: T) { self.value = value }
    func get() -> T { lock.withLock { value } }
    func set(_ v: T) { lock.withLock { value = v } }
}
