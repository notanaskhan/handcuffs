import Foundation
import HCAccess
import HCProtocol
import Testing

@testable import HCClient

/// Live map reader (docs/engine/plan.md § 10.1) over a fake app tree.
@Suite struct MapReaderTests {
    func scene() -> FakeMapAX {
        let ax = FakeMapAX()
        ax.add(10, role: "AXLink", title: "First result")
        ax.add(11, role: "AXButton", description: "Continue")
        ax.add(12, role: "AXSecureTextField", title: "Password", value: "hunter2")
        ax.add(13, role: "AXTextField", title: "Search", value: "typed by the user")
        ax.add(14, role: "AXLink")  // no name of its own: its text child names it
        ax.add(15, role: "AXStaticText", value: "Second result", parent: 14)
        ax.controls = [10, 11, 12, 13, 14]
        return ax
    }

    func built(_ ax: FakeMapAX, text: String? = nil, boxes: Bool = false, previous: MapSnapshot? = nil)
        -> MapSnapshot?
    {
        if case .map(let s) = mapReader(ax).build(pid: 42, text: text, boxes: boxes, previous: previous) {
            return s
        }
        return nil
    }

    @Test func searchResultsBecomeElementsWithIdsLabelsAndFlags() throws {
        let snap = try #require(built(scene()))
        #expect(snap.readiness == .ready)
        #expect(snap.elements.map(\.id) == [1, 2, 3, 4, 5])
        #expect(
            snap.elements.map(\.label) == ["First result", "Continue", "Password", "Search", "Second result"])
        #expect(snap.elements[4].labelIsInferred && !snap.elements[0].labelIsInferred)
        #expect(snap.elements[2].isSensitive && !snap.elements[2].canPress)
        #expect(snap.elements[0].canPress && snap.elements[1].canPress)
        #expect(snap.url == "https://example.test/results" && snap.title == "Results")
        #expect(snap.version == 1)
    }

    @Test func sensitiveAndTextFieldValuesAreNeverRead() throws {
        let ax = scene()
        _ = try #require(built(ax))
        #expect(!ax.valueReads.contains(12))
        #expect(!ax.valueReads.contains(13))
    }

    @Test func chromiumTextTakesItsValueAsName() throws {
        let ax = FakeMapAX()
        ax.add(20, role: "AXGroup", actions: ["AXPress"])
        ax.add(21, role: "AXStaticText", value: "Select", parent: 20)
        ax.controls = []
        ax.named["Select"] = [21]
        let snap = try #require(built(ax, text: "Select"))
        // pass B moved up from the text to its clickable box, named by the text inside
        #expect(snap.elements.count == 1)
        #expect(snap.elements[0].role == "AXGroup" && snap.elements[0].label == "Select")
        #expect(snap.elements[0].labelIsInferred)
    }

    @Test func passCKeepsPlainBoxesThatListPress() throws {
        let ax = scene()
        ax.add(30, role: "AXGroup", title: "Card", actions: ["AXPress"])
        ax.add(31, role: "AXGroup", title: "Wrapper", actions: ["AXShowMenu"])
        ax.anyType = [10, 30, 31]
        let snap = try #require(built(ax, boxes: true))
        #expect(snap.elements.map(\.label).contains("Card"))
        #expect(!snap.elements.map(\.label).contains("Wrapper"))
        #expect(snap.elements.filter { $0.label == "First result" }.count == 1)
    }

    @Test func goneElementsAreDroppedAndABusyReadKeepsTheOldMapStale() throws {
        let ax = scene()
        ax.controls = [10, 99, 11]  // 99 has no read: gone
        let snap = try #require(built(ax))
        #expect(snap.elements.map(\.label) == ["First result", "Continue"])
        let store = MapStore(reader: mapReader(ax), nowMs: { 0 }, schedules: false)
        let first = try #require(store.build(pid: 42, text: nil, boxes: false))
        ax.lock.withLock { ax.reads[11] = .busy }
        let second = try #require(store.build(pid: 42, text: nil, boxes: false))
        #expect(second.stale && second.version == first.version && second.elements == first.elements)
        #expect(ax.globalTimeout == 0.25)
    }

    @Test func fingerprintKeepsVersionAndIdsUntilSomethingChanges() throws {
        let ax = scene()
        let first = try #require(built(ax))
        let same = try #require(built(ax, previous: first))
        #expect(same.version == first.version && same.fingerprint == first.fingerprint)
        ax.add(
            16, role: "AXButton", title: "Accept cookies", frame: AXRect(x: 0, y: 120, width: 90, height: 20))
        ax.controls = [16, 10, 11, 12, 13, 14]
        let changed = try #require(built(ax, previous: same))
        #expect(changed.version == first.version + 1 && changed.fingerprint != first.fingerprint)
        // the old elements keep their ids; the new one takes the next id
        #expect(changed.elements.first { $0.label == "Continue" }?.id == 2)
        #expect(changed.elements.first { $0.label == "Accept cookies" }?.id == 6)
        ax.setLabel(11, "Continue (2)")
        let relabeled = try #require(built(ax, previous: changed))
        #expect(relabeled.version == changed.version + 1)
    }

    @Test func wakeOutcomesStayApart() throws {
        let none = FakeMapAX()
        none.lock.withLock {
            none.kids[2] = []
            none.reads[3] = nil
        }
        #expect(built(none)?.readiness == .noWebContent)
        let empty = FakeMapAX()  // a web area with nothing in it yet
        let clock = MapClock()
        if case .map(let s) = mapReader(empty, clock).build(pid: 1, text: nil, boxes: false, previous: nil) {
            #expect(s.readiness == .notReady && s.elements.isEmpty)
        } else {
            Issue.record("expected a map")
        }
        #expect(clock.now >= MapReader.wakeMaxMs)
        let asleep = scene()
        asleep.awake = false
        #expect(mapReader(asleep).build(pid: 1, text: nil, boxes: false, previous: nil) == .busy)
    }

    @Test func withoutSearchABoundedWalkFindsTheControls() throws {
        let ax = scene()
        ax.controls = nil
        let snap = try #require(built(ax))
        #expect(snap.elements.map(\.label).contains("Continue"))
        #expect(snap.elements.map(\.label).contains("Password"))
    }

    @Test func wireElementsCarryNoValueAndClampTheFrame() throws {
        let snap = try #require(built(scene()))
        let body = snap.elements[3].body
        #expect(body.label == "Search" && body.sensitive == false)
        let data = try JSONEncoder().encode(body)
        #expect(!String(decoding: data, as: UTF8.self).contains("typed by the user"))
        #expect(MapFingerprint.text(snap.fingerprint).count == 20)
    }

    @Test func refreshBumpsTheVersionOnlyWhenControlsChange() throws {
        let ax = scene()
        let store = MapStore(reader: mapReader(ax), nowMs: { 0 }, schedules: false)
        let first = try #require(store.build(pid: 42, text: nil, boxes: false))
        #expect(store.refresh(42) == false)
        ax.setFrame(11, AXRect(x: 100, y: 400, width: 200, height: 30))
        #expect(store.refresh(42) == true)
        #expect(store.current(42)?.version == first.version + 1)
        #expect(store.element(42, version: first.version, id: 2)?.label == "Continue")
    }

    /// Seam review M(c), v1.31: the wire element carries the subrole (AXToggle: a toggle button), cleaned.
    @Test func wireElementsCarryTheSubrole() {
        func body(_ subrole: String?) -> MapElementBody {
            MapElement(
                id: 1, role: "AXCheckBox", subrole: subrole, label: "Bold", labelIsInferred: false,
                frame: AXRect(x: 0, y: 0, width: 10, height: 10), enabled: true, focused: false,
                selected: nil,
                expanded: nil, canPress: true, isSensitive: false, window: 0, node: node(1)
            ).body
        }
        #expect(body("AXToggle").subrole == "AXToggle")
        #expect(body(nil).subrole == nil && body("toggle").subrole == nil && body("AX").subrole == nil)
    }

    /// Seam review M(b): a background refresh never reads a window that turned private: the map is dropped
    /// and the watch stops.
    @Test func refreshDropsTheMapWhenTheWindowIsPrivate() throws {
        let ax = scene()
        let flag = PrivateFlag()
        let store = MapStore(
            reader: mapReader(ax), nowMs: { 0 }, schedules: false, privateWindow: { _ in flag.on })
        _ = try #require(store.build(pid: 42, text: nil, boxes: false))
        store.watch(42)
        flag.on = true
        ax.setFrame(11, AXRect(x: 100, y: 400, width: 200, height: 30))
        #expect(store.refresh(42) == false)
        #expect(store.current(42) == nil)
        #expect(!store.watching(42))
    }
}

final class PrivateFlag: @unchecked Sendable {
    private let lock = NSLock()
    private var value = false
    var on: Bool {
        get { lock.withLock { value } }
        set { lock.withLock { value = newValue } }
    }
}
