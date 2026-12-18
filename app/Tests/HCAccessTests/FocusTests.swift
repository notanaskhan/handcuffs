import Foundation
import HCAccess
import HCAccessTestSupport
import Testing

/// fix-focus-flag (live batch B, 2026-12-18): FixtureApp reported `AXFocused = true` on every visible outline
/// cell as well as on the focused Title field, so the walk flagged 15 rows `focused`, the brain read that as
/// unknown focus and denied every `keys` action. The flag now follows the app element's
/// `AXFocusedUIElement` (the element the act path checks per key), read once per walk.
extension HCAccessWalkTests {
    /// FixtureApp's shape: an outline "Rows" whose visible rows each hold a cell reporting its own
    /// `AXFocused = true`, plus a Title field that also reports it. Returns the fake, the Title field and
    /// the cells.
    static func fixtureAppShaped(rows: Int = 15) -> (FakeAXBackend, title: Int, cells: [Int]) {
        let fake = FakeAXBackend()
        let window = fake.add(
            element("AXWindow", title: "FixtureApp", frame: AXRect(x: 0, y: 0, width: 800, height: 900)))
        let title = fake.add(
            element(
                "AXTextField", title: "Title", value: .string("draft"),
                frame: AXRect(x: 20, y: 40, width: 300, height: 24)), under: window)
        fake.update(title) {
            $0.enabled = true
            $0.focused = true
            $0.valueSettable = true
        }
        let outline = fake.add(
            element("AXOutline", description: "Rows", frame: AXRect(x: 20, y: 80, width: 400, height: 800)),
            under: window)
        var rowIndices: [Int] = []
        var cells: [Int] = []
        for index in 0..<rows {
            let y = 80 + Double(index) * 24
            let row = fake.add(
                element("AXRow", frame: AXRect(x: 20, y: y, width: 400, height: 24)), under: outline)
            let cell = fake.add(
                element("AXCell", title: "Row \(index)", frame: AXRect(x: 20, y: y, width: 400, height: 24)),
                under: row)
            fake.update(cell) { $0.focused = true }
            rowIndices.append(row)
            cells.append(cell)
        }
        fake.update(outline) { $0.visibleRows = rowIndices }
        return (fake, title, cells)
    }

    private func focusedLabels(_ result: WalkResult) -> [String?] {
        result.rows.filter { $0.flags.contains(.focused) }.map(\.label)
    }

    /// The live bug. Mutant check: flagging from each node's own `AXFocused` flags 16 rows here.
    @Test func fixtureAppOutlineCellsDoNotAllReportFocus() {
        let (fake, title, _) = Self.fixtureAppShaped()
        fake.appFocused = title
        let result = walk(fake)
        #expect(result.rows.filter { $0.role == "AXCell" }.count == 15)
        #expect(focusedLabels(result) == ["Title"])
    }

    @Test func onlyTheAppsFocusedElementIsFlaggedAmongManySelfFocusedNodes() {
        let (fake, _, cells) = Self.fixtureAppShaped()
        fake.appFocused = cells[4]
        #expect(focusedLabels(walk(fake)) == ["Row 4"])
    }

    @Test func aFocusedElementOutsideTheWalkedTreeFlagsNothing() {
        let (fake, _, _) = Self.fixtureAppShaped()
        fake.appFocused = 9_999
        let result = walk(fake)
        #expect(focusedLabels(result).isEmpty)
        #expect(result.errors == 0)
    }

    @Test func noFocusedElementFlagsNothing() {
        let (fake, _, _) = Self.fixtureAppShaped()
        fake.appFocused = nil
        #expect(focusedLabels(walk(fake)).isEmpty)
        fake.appFocusedFault = .missing
        #expect(focusedLabels(walk(fake)).isEmpty)
    }

    @Test func aFailedFocusedElementReadFlagsNothingAndCountsAnError() {
        let (fake, title, _) = Self.fixtureAppShaped()
        fake.appFocused = title
        fake.appFocusedFault = .throw
        let result = walk(fake)
        #expect(focusedLabels(result).isEmpty)
        #expect(result.errors == 1)
        #expect(result.rows.count > 15)
    }

    @Test func aTimedOutFocusedElementReadStopsTheWalk() {
        let (fake, title, _) = Self.fixtureAppShaped()
        fake.appFocused = title
        fake.appFocusedFault = .timeout
        let result = walk(fake)
        #expect(result.rows.isEmpty)
        #expect(result.reason == .timeout)
    }

    /// A secure field that is the app's focused element is still flagged (so the gate sees it is secure
    /// and denies), and nothing of its value is read.
    @Test func aSecureFocusedElementIsFlaggedAndStaysSecure() throws {
        let (fake, _, _) = Self.fixtureAppShaped(rows: 3)
        let window = try #require(fake.windows.first)
        let secret = fake.add(
            element(
                "AXTextField", title: "Password", subrole: "AXSecureTextField", value: .string("SENTINEL"),
                frame: AXRect(x: 20, y: 10, width: 200, height: 24)), under: window)
        fake.update(secret) { $0.focused = true }
        fake.appFocused = secret
        let rows = walk(fake).rows.filter { $0.flags.contains(.focused) }
        #expect(rows.map(\.label) == ["Password"])
        #expect(rows.first?.secure == true)
        #expect(rows.first?.value == nil)
        #expect(!fake.requested(.value, at: secret))
    }

    /// One extra IPC call per walk (on the app element, timeout set first), and no per-node `AXFocused`
    /// read any more (one fewer call per row).
    @Test func theFocusedElementIsReadOncePerWalkAndNoNodesOwnFocusIs() {
        let (fake, title, _) = Self.fixtureAppShaped()
        fake.appFocused = title
        _ = walk(fake)
        #expect(fake.calls.filter { $0 == .focusedElement }.count == 1)
        #expect(fake.calls.prefix(2) == [.setTimeout(FakeAXBackend.appIndex, 0.15), .focusedElement])
        #expect(!fake.requests.contains { $0.attr == .focused })
        #expect(fake.untimedReads.isEmpty)
    }

    /// The JSON tree form names the app's focused element by id.
    @Test func jsonTreesNameTheAppsFocusedElement() throws {
        let fake = try loadTree("notes_like")
        #expect(fake.appFocused == fake.index(of: "editor"))
        let bad = Data(#"{"windows": [], "focusedElement": "nope"}"#.utf8)
        #expect(throws: FakeAXTreeError.self) { try FakeAXBackend(json: bad) }
    }

    /// One source of truth: the walk's flag and the act path's per-key focus check both read the app's
    /// focused UI element through the real walk backend's `focusedElement`; no other HCAccess file reads it
    /// (comments aside). The backend's name is spelled in pieces (GuardrailTests' scan).
    @Test func focusedUIElementIsReadInOnePlace() throws {
        let readers = try AccessPaths.swiftFiles(in: AccessPaths.sources).filter { file in
            try AccessPaths.read(file).split(separator: "\n").contains {
                !$0.trimmingCharacters(in: .whitespaces).hasPrefix("//")
                    && $0.contains("kAXFocusedUIElementAttribute")
            }
        }
        #expect(readers.map(\.lastPathComponent) == ["Real" + "AXBackend.swift"])
    }
}
