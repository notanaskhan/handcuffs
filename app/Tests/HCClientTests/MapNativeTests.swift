import Foundation
import HCAccess
import HCInput
import HCProtocol
import Testing

@testable import HCClient

/// v1.29 native map (docs/engine/plan.md § 5 Release 3 item 1) on fakes: a window with no page-sized web area.
/// Node 1 is the app, 2 the window (1200 x 900 at 0,0); tests add the rest under it.
func nativeScene() -> FakeMapAX {
    let ax = FakeMapAX()
    ax.goNative()
    ax.add(20, role: "AXToolbar", frame: AXRect(x: 0, y: 0, width: 1200, height: 50), parent: 2)
    ax.add(
        21, role: "AXButton", description: "New", frame: AXRect(x: 10, y: 10, width: 30, height: 30),
        parent: 20,
        actions: ["AXPress"])
    ax.add(
        22, role: "AXStaticText", frame: AXRect(x: 300, y: 60, width: 100, height: 20), value: "Notes",
        parent: 2)
    ax.add(23, role: "AXScrollArea", frame: AXRect(x: 0, y: 100, width: 600, height: 300), parent: 2)
    ax.add(24, role: "AXOutline", frame: AXRect(x: 0, y: 100, width: 600, height: 900), parent: 23)
    for (i, id) in [30, 31, 32].enumerated() {  // rows: the third is below the scroll area's visible part
        let y = 100 + Double(i) * 180
        ax.add(id, role: "AXRow", frame: AXRect(x: 0, y: y, width: 600, height: 40), parent: 24)
        ax.add(id + 10, role: "AXCell", frame: AXRect(x: 0, y: y, width: 600, height: 40), parent: id)
        ax.add(
            id + 20, role: "AXStaticText", frame: AXRect(x: 10, y: y + 10, width: 200, height: 20),
            value: "Note \(i + 1)", parent: id + 10)
    }
    ax.add(
        25, role: "AXCheckBox", title: "Pinned", frame: AXRect(x: 700, y: 120, width: 80, height: 20),
        parent: 2,
        actions: ["AXPress"])
    ax.add(
        26, role: "AXPopUpButton", description: "Sort", frame: AXRect(x: 700, y: 160, width: 80, height: 20),
        value: "Date", parent: 2, actions: ["AXPress", "AXShowMenu"])
    ax.add(
        27, role: "AXTextField", title: "Title", frame: AXRect(x: 700, y: 200, width: 200, height: 24),
        value: "draft", parent: 2)
    return ax
}

/// A menu bar: the system's menu first (never listed), then File with New (cmd+n), Duplicate (cmd+shift+s),
/// a separator, and Open Recent > Clear Menu.
func addMenus(_ ax: FakeMapAX) {
    ax.lock.withLock { ax.menuBarID = 100 }
    ax.add(101, role: "AXMenuBarItem", title: "Apple", parent: 100)
    ax.add(102, role: "AXMenu", parent: 101)
    ax.add(
        103, role: "AXMenuItem", title: "Shut Down", frame: .init(x: 0, y: 0, width: 0, height: 0),
        parent: 102)
    ax.add(104, role: "AXMenuBarItem", title: "Notes", parent: 100)  // the app menu: no submenus listed
    ax.add(105, role: "AXMenu", parent: 104)
    ax.add(106, role: "AXMenuItem", title: "Services", parent: 105)
    ax.add(107, role: "AXMenu", parent: 106)
    ax.add(108, role: "AXMenuItem", title: "Services Settings", parent: 107, actions: ["AXPress"])
    ax.add(
        110, role: "AXMenuBarItem", title: "File", frame: .init(x: 40, y: 0, width: 40, height: 24),
        parent: 100)
    ax.add(111, role: "AXMenu", frame: .init(x: 0, y: 0, width: 0, height: 0), parent: 110)
    let zero = AXRect(x: 0, y: 0, width: 0, height: 0)
    ax.add(112, role: "AXMenuItem", title: "New", frame: zero, parent: 111, actions: ["AXPress"])
    ax.setAttr(112, "AXMenuItemCmdChar", "N")
    ax.setAttr(112, "AXMenuItemCmdModifiers", "0")
    ax.add(113, role: "AXMenuItem", title: "Duplicate", frame: zero, parent: 111, actions: ["AXPress"])
    ax.setAttr(113, "AXMenuItemCmdChar", "S")
    ax.setAttr(113, "AXMenuItemCmdModifiers", "1")
    ax.add(114, role: "AXMenuItem", frame: zero, parent: 111)  // a separator: no title
    ax.add(115, role: "AXMenuItem", title: "Open Recent", frame: zero, parent: 111)
    ax.add(116, role: "AXMenu", frame: zero, parent: 115)
    ax.add(117, role: "AXMenuItem", title: "Clear Menu", frame: zero, parent: 116, actions: ["AXPress"])
}

@Suite struct MapNativeTests {
    func native(
        _ ax: FakeMapAX, lists: Bool = false, menus: Bool = false, text: String? = nil,
        previous: MapSnapshot? = nil, clock: MapClock = MapClock()
    ) -> MapSnapshot? {
        guard
            case .map(let s) = mapReader(ax, clock).build(
                pid: 1, text: text, boxes: false, lists: lists, previous: previous, menus: menus,
                expectWeb: false)
        else { return nil }
        return s
    }

    @Test func aNativeWindowIsMappedAtOnceWithItsControlsAndVisibleRows() throws {
        let ax = nativeScene()
        let clock = MapClock()
        let snap = try #require(native(ax, clock: clock))
        #expect(snap.native && snap.readiness == .ready && clock.now == 0)  // no wait for a web area
        #expect(snap.visible == AXRect(x: 0, y: 0, width: 1200, height: 900))
        let labels = snap.elements.map { "\($0.role) \($0.label ?? "-")" }
        #expect(labels.contains("AXButton New") && labels.contains("AXCheckBox Pinned"))
        #expect(labels.contains("AXRow Note 1") && labels.contains("AXRow Note 2"))
        #expect(!labels.contains("AXRow Note 3"))  // outside the scroll area's visible part
        #expect(!snap.elements.contains { $0.role == "AXStaticText" })
        #expect(snap.elements.allSatisfy(\.native) && !snap.elements.contains { $0.menu })
        let row = try #require(snap.elements.first { $0.label == "Note 1" })
        #expect(row.labelIsInferred && row.canPress)
        // the text field's value never becomes its label
        #expect(snap.elements.first { $0.role == "AXTextField" }?.label == "Title")
        #expect(!ax.valueReads.contains(27))
    }

    @Test func aWebHostWaitsForItsPageThenMapsTheWindowNatively() {
        let ax = nativeScene()
        let clock = MapClock()
        guard case .map(let s) = mapReader(ax, clock).build(pid: 1, text: nil, boxes: false, previous: nil)
        else {
            Issue.record("expected a map")
            return
        }
        #expect(s.readiness == .ready && s.native && !s.elements.isEmpty)
        #expect(clock.now >= MapReader.noWebMs)  // it waited for a web area first
    }

    @Test func tablesGiveTheirVisibleRowsAndAPageSizedWebAreaStaysAWebMap() throws {
        let ax = nativeScene()
        ax.lock.withLock { ax.lists[24] = ["AXVisibleRows": [31]] }
        let snap = try #require(native(ax))
        #expect(snap.elements.filter { $0.role == "AXRow" }.map(\.label) == ["Note 2"])
        let web = FakeMapAX()  // the default scene: a web area over most of its window
        web.add(10, role: "AXButton", title: "Continue")
        web.controls = [10]
        guard
            case .map(let page) = mapReader(web).build(
                pid: 1, text: nil, boxes: false, previous: nil, expectWeb: false)
        else { throw CancellationError() }
        #expect(!page.native && page.elements.map(\.label) == ["Continue"])
    }

    @Test func aSmallWebAreaAddsItsOwnControlsAsWebContent() throws {
        let ax = nativeScene()
        ax.add(28, role: "AXWebArea", frame: AXRect(x: 700, y: 400, width: 400, height: 200), parent: 2)
        ax.add(
            29, role: "AXButton", title: "Submit", frame: AXRect(x: 720, y: 420, width: 80, height: 24),
            parent: 28)
        ax.controls = [29]
        let snap = try #require(native(ax))
        let submit = try #require(snap.elements.first { $0.label == "Submit" })
        #expect(!submit.native && snap.native)
        #expect(snap.elements.first { $0.label == "Pinned" }?.native == true)
    }

    @Test func theWalkKeepsToItsBudgetAndDeadline() throws {
        let ax = nativeScene()
        for top in 0..<50 {  // 50 groups of 20 groups: more than the node budget
            ax.add(1000 + top, role: "AXGroup", frame: AXRect(x: 0, y: 500, width: 10, height: 10), parent: 2)
            for inner in 0..<20 {
                ax.add(
                    2000 + top * 20 + inner, role: "AXGroup",
                    frame: AXRect(x: 0, y: 500, width: 10, height: 10),
                    parent: 1000 + top)
            }
        }
        let snap = try #require(native(ax))
        #expect(snap.truncated)
        let slow = nativeScene()
        let clock = MapClock()
        slow.readHook = { _ in clock.sleep(100) }  // every read takes 100 ms
        let late = try #require(native(slow, clock: clock))
        #expect(late.truncated && clock.now < 6_000)  // 1,000 reads would take 100 s
    }

    @Test func menusListTheCommandsWithTheirShortcutsButNeverTheSystemMenu() throws {
        let ax = nativeScene()
        addMenus(ax)
        let snap = try #require(native(ax, menus: true))
        let menu = snap.elements.filter(\.menu)
        #expect(
            menu.map { $0.label ?? "" } == [
                "Notes", "Services", "File", "New", "Duplicate", "Open Recent", "Clear Menu",
            ])
        #expect(menu.first { $0.label == "New" }?.keys == "cmd+n")
        #expect(menu.first { $0.label == "Duplicate" }?.keys == "cmd+shift+s")
        #expect(menu.first { $0.label == "New" }?.near == "File")
        #expect(menu.first { $0.label == "Clear Menu" }?.near == "Open Recent")
        #expect(menu.allSatisfy { $0.canPress && $0.native })
        #expect(menu.first { $0.label == "New" }?.body.menu == true)
        #expect(menu.first { $0.label == "New" }?.body.keys == "cmd+n")
        // a named search lists only the matching commands (and their menu)
        let named = try #require(native(nativeScene(), text: "clear"))
        #expect(named.elements.filter(\.menu).isEmpty)  // no menu bar in that scene
        let other = nativeScene()
        addMenus(other)
        let found = try #require(native(other, text: "clear"))
        #expect(found.elements.filter(\.menu).map { $0.label ?? "" } == ["File", "Clear Menu"])
    }

    @Test(
        arguments: [
            ("N", nil, 0, "cmd+n"), ("Q", nil, 1, "cmd+shift+q"), ("x", nil, 6, "cmd+ctrl+opt+x"),
            ("\u{238B}", 53, 2, "cmd+opt+esc"), (",", nil, 0, nil), ("N", nil, 8, nil),
            ("\u{F704}", 122, 8, "f1"),
            ("5", nil, 4, "cmd+ctrl+5"),
        ] as [(String, Int?, Int, String?)])
    func shortcutsUseTheKeyGrammar(_ char: String, _ vk: Int?, _ mods: Int, _ want: String?) {
        let got = MapReader.keys(char: char, virtualKey: vk, modifiers: mods)
        #expect(got == want)
        if let got { #expect(KeyCombo.parse(got) != nil) }
    }

    @Test func nativeListsReadAncestryAndTheWalksTexts() throws {
        let ax = nativeScene()
        let snap = try #require(native(ax, lists: true))
        let rows = snap.elements.filter { $0.role == "AXRow" }
        #expect(rows.count == 2 && rows.allSatisfy { $0.group != nil })
        // each row is its own texts' ancestor group, and those groups share the outline as parent
        let groups = rows.compactMap { $0.group.map { snap.groups[$0 - 1] } }
        #expect(groups.allSatisfy { $0.role == "AXRow" } && Set(groups.map(\.parent)).count == 1)
        #expect(snap.texts.map(\.label).contains("Note 1") && snap.texts.map(\.label).contains("Notes"))
    }

    @Test func theRefreshComparesTheNativeControls() throws {
        let ax = nativeScene()
        let clock = MapClock()
        let store = MapStore(
            reader: mapReader(ax, clock), nowMs: { clock.now }, schedules: false, webHost: { _ in false })
        let first = try #require(store.build(pid: 1, text: nil, boxes: false))
        #expect(first.native && !store.refresh(1))
        ax.setLabel(25, "Pinned (2)")
        #expect(store.refresh(1))
        #expect(store.current(1)?.version == first.version + 1)
    }
}

extension MapNativeTests {
    @Test func anOpenPopUpsMenuItemsAreInTheMapAndAClosedOnesAreNot() throws {
        let ax = nativeScene()
        ax.add(70, role: "AXMenu", frame: AXRect(x: 0, y: 0, width: 0, height: 0), parent: 26)
        ax.add(
            71, role: "AXMenuItem", title: "Name", frame: AXRect(x: 0, y: 0, width: 0, height: 0), parent: 70)
        #expect(try #require(native(ax)).elements.allSatisfy { $0.label != "Name" })
        ax.setFrame(70, AXRect(x: 700, y: 180, width: 120, height: 60))
        ax.setFrame(71, AXRect(x: 700, y: 1000, width: 120, height: 20))  // below the window: still listed
        let open = try #require(native(ax))
        #expect(open.elements.first { $0.label == "Name" }?.native == true)
    }
}

extension MapNativeTests {
    /// Security review HIGH: a Window menu lists every open window's title, a private window behind the front
    /// one included; that list (and any item named like a window) is never in the map.
    @Test func windowTitlesNeverReachTheMapThroughTheWindowMenu() throws {
        let ax = nativeScene()
        addMenus(ax)
        ax.add(
            9, role: "AXWindow", title: "Private Page", frame: AXRect(x: 0, y: 0, width: 800, height: 600),
            parent: 1)
        ax.lock.withLock { ax.kids[1] = [2, 9] }
        let zero = AXRect(x: 0, y: 0, width: 0, height: 0)
        ax.add(120, role: "AXMenuBarItem", title: "Window", parent: 100)
        ax.add(121, role: "AXMenu", parent: 120)
        ax.add(122, role: "AXMenuItem", title: "Minimize", frame: zero, parent: 121, actions: ["AXPress"])
        ax.add(123, role: "AXMenuItem", frame: zero, parent: 121)  // separator
        ax.add(124, role: "AXMenuItem", title: "Results", frame: zero, parent: 121, actions: ["AXPress"])
        ax.setAttr(124, "AXMenuItemMarkChar", "\u{2713}")
        ax.add(125, role: "AXMenuItem", title: "Private Page", frame: zero, parent: 121, actions: ["AXPress"])
        ax.add(126, role: "AXMenuItem", title: "Other Window", frame: zero, parent: 121, actions: ["AXPress"])
        let snap = try #require(native(ax, menus: true))
        let labels = snap.elements.filter { $0.menu }.map { $0.label ?? "" }
        #expect(labels.contains("Minimize") && labels.contains("Window"))
        #expect(!labels.contains("Results") && !labels.contains("Private Page"))
        #expect(!labels.contains("Other Window") && !labels.contains("Services Settings"))
        let found = try #require(native(ax, text: "private"))
        #expect(found.elements.allSatisfy { $0.label != "Private Page" })
    }
}
