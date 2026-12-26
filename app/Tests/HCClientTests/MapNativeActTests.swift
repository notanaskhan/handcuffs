import Foundation
import HCAccess
import HCInput
import HCInputTestSupport
import HCProtocol
import Testing

@testable import HCClient

/// v1.29 native actor and verifier on fakes: AXPress for native controls that list it, real clicks for rows,
/// fields and web content; the effect judged from the window (sheet, title, value, rows).
final class NativeRig: @unchecked Sendable {
    let cu = CuRig()
    let ax = nativeScene()
    let clock = MapClock()
    let store: MapStore
    let pressed = Locked<[Int]>([])
    /// What a press does (by node id), on the fake.
    var onPress: @Sendable (Int) -> PressCode = { _ in .success }

    init(menus: Bool = false) {
        if menus { addMenus(ax) }
        let ax = ax
        ax.hit = { x, y in
            [21, 25, 26, 27, 30, 31].first { ax.frame($0)?.contains(x, y) == true }
        }
        let clock = clock
        store = MapStore(
            reader: mapReader(ax, clock), nowMs: { clock.now }, schedules: false, webHost: { _ in false })
        _ = store.build(pid: CuRig.pid, text: nil, boxes: false, menus: menus)
    }

    var actor: MapActor {
        let input = CuInput(checks: cu.checks, ledger: cu.ledger)
        let ax = ax
        let clock = clock
        var actor = MapActor(
            input: input, store: store, ax: ax, verifier: MapVerifier(ax: ax, reader: mapReader(ax, clock)),
            hitAt: { _, x, y in ax.elementAt(x: x, y: y) }, nowMs: { clock.now })
        actor.axPress = { [self] node in
            let id = FakeMapAX.id(node)
            pressed.set(pressed.get() + [id])
            return onPress(id)
        }
        return actor
    }

    func act(_ kind: String, _ label: String, expected: String = "any", text: String? = nil) throws
        -> MapActor.Done
    {
        let snap = try #require(store.current(CuRig.pid))
        let el = try #require(snap.elements.first { $0.label == label })
        let map: [String: Any] = [
            "map_version": snap.version, "element_id": el.id, "kind": kind, "expected": expected,
            "drop": NSNull(),
            "judged": [
                "role": el.role, "label": label, "sensitive": el.isSensitive,
                "near": el.near.map { $0 as Any } ?? NSNull(), "inferred": el.labelIsInferred,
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

@Suite struct MapNativeActTests {
    @Test func aNativeButtonIsPressedThroughAccessibilityAndASheetConfirmsIt() throws {
        let rig = NativeRig()
        let ax = rig.ax
        rig.onPress = { id in
            if id == 21 {
                ax.add(60, role: "AXSheet", frame: AXRect(x: 300, y: 100, width: 400, height: 300), parent: 2)
            }
            return .success
        }
        let done = try rig.act("click", "New", expected: "menu")
        #expect(done.status == .done && done.outcome?.outcome == .confirmed)
        #expect(done.outcome?.effectSeen == .window && done.outcome?.routeUsed == .press)
        #expect(rig.pressed.get() == [21])
        #expect(rig.cu.sink.events.isEmpty && rig.cu.sink.motions.isEmpty)  // no mouse at all
    }

    @Test func aPressThatTimedOutMayStillHavePressedAndTheVerifierJudges() throws {
        let rig = NativeRig()
        let ax = rig.ax
        rig.onPress = { _ in
            ax.setValue(25, "1")
            return .cannotComplete
        }
        let done = try rig.act("click", "Pinned", expected: "control")
        #expect(done.outcome?.outcome == .confirmed && done.outcome?.effectSeen == .control)
        #expect(rig.pressed.get() == [25])  // once, never retried
    }

    @Test func aDeadPressIsNoEffect() throws {
        let rig = NativeRig()
        let done = try rig.act("click", "Pinned", expected: "control")
        #expect(done.outcome?.outcome == .noEffect && done.outcome?.routeUsed == .press)
    }

    @Test func aPopUpsSettingAndItsOpenMenuAreControlChanges() throws {
        let rig = NativeRig()
        let ax = rig.ax
        rig.onPress = { _ in
            ax.add(61, role: "AXMenu", frame: AXRect(x: 700, y: 180, width: 120, height: 80), parent: 26)
            return .success
        }
        let opened = try rig.act("click", "Sort", expected: "menu")
        #expect(opened.outcome?.outcome == .confirmed && opened.outcome?.effectSeen == .control)
        let rig2 = NativeRig()
        let ax2 = rig2.ax
        rig2.onPress = { _ in
            ax2.setValue(26, "Title")
            return .success
        }
        let set = try rig2.act("click", "Sort", expected: "control")
        #expect(set.outcome?.effectSeen == .control)
    }

    @Test func rowsAndFieldsGetARealClickAndAnUnpressableControlToo() throws {
        let rig = NativeRig()
        let ax = rig.ax
        rig.cu.sink.afterPost = { event in
            if !event.down { ax.lock.withLock { ax.reads[30]?.selected = true } }
        }
        let row = try rig.act("click", "Note 1", expected: "control")
        #expect(row.outcome?.routeUsed == .click && row.outcome?.outcome == .confirmed)
        #expect(rig.pressed.get().isEmpty && rig.cu.sink.events.map(\.down) == [true, false])
        let rig2 = NativeRig()
        rig2.ax.lock.withLock { rig2.ax.acts[25] = ["AXShowMenu"] }  // no AXPress listed: a real click
        _ = try rig2.act("click", "Pinned", expected: "control")
        #expect(rig2.pressed.get().isEmpty && !rig2.cu.sink.events.isEmpty)
    }

    @Test func aMenuCommandIsPressedNeverClickedAndRowsAddedBelowTheFoldCount() throws {
        let rig = NativeRig(menus: true)
        let ax = rig.ax
        ax.lock.withLock { ax.counts[24] = ["AXRows": 3] }
        _ = rig.store.build(pid: CuRig.pid, text: nil, boxes: false, menus: true)
        rig.onPress = { id in
            if id == 110 { ax.setFrame(111, AXRect(x: 40, y: 24, width: 200, height: 120)) }  // File opens
            if id == 113 { ax.lock.withLock { ax.counts[24] = ["AXRows": 4] } }  // a new row, out of view
            return .success
        }
        let done = try rig.act("click", "Duplicate", expected: "any")
        #expect(rig.pressed.get() == [110, 113])  // its menu opened first (AppKit validates the items then)
        #expect(done.outcome?.outcome == .confirmed && done.outcome?.effectSeen == .layout)
        #expect(done.outcome?.routeUsed == .press && rig.cu.sink.events.isEmpty)
        let typed = try rig.act("focus", "Duplicate")
        #expect(typed.status == .refused && typed.reason == .unsupported)
    }

    @Test func theUsersInputAndAChangedTargetStopANativePress() throws {
        let rig = NativeRig()
        rig.cu.userActive = true
        let held = try rig.act("click", "New")
        #expect(held.status == .refused && held.reason == .userActive && rig.pressed.get().isEmpty)
        let moved = NativeRig()
        let ax = moved.ax
        ax.readHook = { id in if id == 21 { ax.lock.withLock { ax.reads[21]?.description = "Delete" } } }
        let stale = try moved.act("click", "New")
        #expect(stale.status == .refused && stale.reason == .stale && moved.pressed.get().isEmpty)
    }

    @Test func aTitleChangeConfirmsAPage() throws {
        let rig = NativeRig()
        let ax = rig.ax
        rig.onPress = { _ in
            ax.setLabel(2, "Note 2")
            return .success
        }
        let done = try rig.act("click", "New", expected: "page")
        #expect(done.outcome?.outcome == .confirmed && done.outcome?.effectSeen == .title)
    }
}

extension MapNativeActTests {
    @Test func aRewrittenStatusTextConfirmsAnyPress() throws {
        let rig = NativeRig()
        let ax = rig.ax
        rig.onPress = { _ in
            ax.setValue(22, "Sent (stub)")
            return .success
        }
        let done = try rig.act("click", "New", expected: "any")
        #expect(done.outcome?.outcome == .confirmed && done.outcome?.effectSeen == .layout)
    }
}

extension MapNativeActTests {
    @Test func aMenuCommandDisabledOnceItsMenuOpensIsNotPressedAndTheMenuCloses() throws {
        let rig = NativeRig(menus: true)
        let ax = rig.ax
        rig.onPress = { id in
            if id == 110 {
                ax.setFrame(111, AXRect(x: 40, y: 24, width: 200, height: 120))
                ax.lock.withLock { ax.reads[113]?.enabled = false }  // validated: not available now
            }
            return .success
        }
        let done = try rig.act("click", "Duplicate", expected: "any")
        #expect(done.status == .refused && done.reason == .disabled)
        #expect(rig.pressed.get() == [110] && !rig.cu.sink.events.isEmpty)  // Escape closed the menu
        let never = NativeRig(menus: true)  // a menu that never shows: nothing pressed but the menu bar item
        let stale = try never.act("click", "Duplicate", expected: "any")
        #expect(stale.reason == .stale && never.pressed.get() == [110])
    }

    @Test func anAXErrorThatMayHavePressedIsJudgedNotRefused() throws {
        let rig = NativeRig()
        let ax = rig.ax
        rig.onPress = { _ in
            ax.setValue(25, "1")
            return .other(-25200)
        }
        let done = try rig.act("click", "Pinned", expected: "control")
        #expect(done.status == .done && done.outcome?.outcome == .confirmed && rig.pressed.get() == [25])
    }

    @Test func aWindowUnderASheetOrBehindAnotherWindowIsCovered() throws {
        let rig = NativeRig()
        rig.ax.add(60, role: "AXSheet", frame: AXRect(x: 300, y: 100, width: 400, height: 300), parent: 2)
        let done = try rig.act("click", "Pinned", expected: "control")
        #expect(done.status == .refused && done.reason == .covered && rig.pressed.get().isEmpty)
    }
}
