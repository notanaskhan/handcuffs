import HCAccess
import HCAccessTestSupport
import HCProtocol
import Testing

/// F137: each row's nearest modal container, from the role and subrole reads the walk already makes.
extension HCAccessWalkTests {
    /// A standard window holding a plain button, a sheet (with a button), a popover (with a button), a web
    /// dialog group (with a button) and, after them, another plain button; then a dialog window with a sheet.
    static func containerTree() -> FakeAXBackend {
        let fake = FakeAXBackend()
        let main = fake.add(element("AXWindow", title: "Doc", subrole: "AXStandardWindow"))
        fake.add(element("AXButton", title: "Before"), under: main)
        let sheet = fake.add(element("AXSheet", title: "Sheet"), under: main)
        fake.add(element("AXButton", title: "In sheet"), under: sheet)
        let popover = fake.add(element("AXPopover", title: "Pop"), under: main)
        fake.add(element("AXButton", title: "In popover"), under: popover)
        let web = fake.add(
            element("AXGroup", title: "Web dialog", subrole: "AXApplicationDialog"), under: main)
        fake.add(element("AXButton", title: "In web dialog"), under: web)
        let alert = fake.add(
            element("AXGroup", title: "Web alert", subrole: "AXApplicationAlertDialog"), under: main)
        fake.add(element("AXButton", title: "In web alert"), under: alert)
        fake.add(element("AXButton", title: "After"), under: main)
        let dialog = fake.add(element("AXWindow", title: "Dlg", subrole: "AXDialog"))
        fake.add(element("AXButton", title: "In dialog"), under: dialog)
        let inner = fake.add(element("AXSheet", title: "Inner"), under: dialog)
        fake.add(element("AXButton", title: "In inner sheet"), under: inner)
        return fake
    }

    private func containers(_ fake: FakeAXBackend) -> [String: WalkContainer] {
        Dictionary(
            uniqueKeysWithValues: walk(fake).rows.compactMap { row in row.label.map { ($0, row.container) } })
    }

    @Test func eachRowGetsItsNearestModalContainer() {
        let got = containers(Self.containerTree())
        #expect(got["Doc"] == WalkContainer.none)
        #expect(got["Before"] == WalkContainer.none)
        #expect(got["Sheet"] == .sheet)
        #expect(got["In sheet"] == .sheet)
        #expect(got["In popover"] == .popover)
        #expect(got["In web dialog"] == .dialog)
        #expect(got["In web alert"] == .dialog)
        #expect(got["After"] == WalkContainer.none)  // context never leaks sideways
        #expect(got["In dialog"] == .dialog)
        #expect(got["In inner sheet"] == .sheet)  // the nearest wins
    }

    /// Structure, not vocabulary (music-fixes, human 2026-12-22): only a dialog subrole makes a root window a
    /// dialog; standard, floating, unknown, misspelt or unreadable subroles are a normal window.
    @Test(arguments: ["AXDialog", "AXSystemDialog"])
    func aDialogSubroleIsADialog(subrole: String) {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow", title: "W", subrole: subrole))
        fake.add(element("AXButton", title: "B"), under: window)
        #expect(containers(fake)["B"] == .dialog)
    }

    @Test(arguments: [
        "AXStandardWindow", "AXFloatingWindow", "AXSystemFloatingWindow", "AXUnknown", "axdialog",
        "AXDialog ",
    ])
    func anyOtherRootSubroleIsANormalWindow(subrole: String) {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow", title: "W", subrole: subrole))
        fake.add(element("AXButton", title: "B"), under: window)
        #expect(containers(fake)["B"] == WalkContainer.none)
    }

    @Test func aMissingRootSubroleOrANonWindowRootIsANormalWindow() {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow", title: "W"))
        fake.add(element("AXButton", title: "B"), under: window)
        let odd = fake.add(element("AXGroup", title: "G", subrole: "AXStandardWindow"))
        fake.add(element("AXButton", title: "C"), under: odd)
        let got = containers(fake)
        #expect(got["B"] == WalkContainer.none)
        #expect(got["C"] == WalkContainer.none)
    }

    /// music-fixes: Music's main window as probed read-only on 2026-12-22 (macOS 27.2): a standard window, a
    /// split group, SwiftUI hosting views, buttons by description. Every button is in a normal window.
    @Test func aSwiftUIHostedButtonInAStandardWindowIsInANormalWindow() {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow", title: "Music", subrole: "AXStandardWindow"))
        let split = fake.add(element("AXSplitGroup"), under: window)
        let host = fake.add(element("AXGroup", subrole: "AXHostingView"), under: split)
        fake.add(element("AXButton", title: "Start Listening"), under: host)
        #expect(containers(fake)["Start Listening"] == WalkContainer.none)
    }

    @Test func aDefaultRowIsModalFailClosed() {
        #expect(WalkRow(role: "AXButton").container == .dialog)
    }

    @Test func theWireElementCarriesTheContainer() {
        let rows = walk(Self.containerTree()).rows
        let elements = ObservationRows.elements(from: rows)
        #expect(
            zip(rows, elements).allSatisfy { row, element in
                element.container.rawValue == row.container.rawValue
            })
        #expect(Set(elements.map(\.container)) == [ElementContainer.none, .sheet, .popover, .dialog])
    }

    /// No new AX read: the call log of this tree is pinned at its pre-F137 length (measured on main before
    /// the walker change: 160 calls). fix-focus-flag: 146, one app-level focused-element read instead of the
    /// 15 per-row `AXFocused` reads. F186 Rev 3: 148, one `AXDefaultButton` read per root window (two here).
    static let pinnedCalls = 148

    @Test func containerAddsNoBackendCall() {
        let fake = Self.containerTree()
        _ = walk(fake)
        #expect(fake.calls.count == Self.pinnedCalls)
    }
}
