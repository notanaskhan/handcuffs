import Foundation
import HCAccess
import HCAccessTestSupport
import HCProtocol
import Testing

/// F025 phase B: fingerprints of real walks over the fake backend (walker hook, refs, content gathering).
extension HCAccessFingerprintTests {
    func node(
        _ role: String?, _ title: String? = nil, value: AXAttrValue = .missing, frame: AXRect? = nil,
        subrole: String? = nil
    ) -> FakeAXBackend.Element {
        FakeAXBackend.Element(role: role, subrole: subrole, title: title, value: value, frame: frame)
    }

    func rect(_ x: Double, _ y: Double, _ w: Double, _ h: Double) -> AXRect {
        AXRect(x: x, y: y, width: w, height: h)
    }

    /// A form window at (`windowX`, 100): group > [title text, Save button, Name field, Password field].
    struct Form {
        let fake: FakeAXBackend
        let window: Int
        let group: Int
        let save: Int
        let name: Int
        let password: Int
    }

    func form(windowX: Double = 100, saveX: Double = 100, typed: String = "", secret: String = "SENTINEL")
        -> Form
    {
        let fake = FakeAXBackend()
        let window = fake.add(node("AXWindow", "Sign up", frame: rect(windowX, 100, 800, 600)))
        let group = fake.add(node("AXGroup", frame: rect(windowX, 100, 800, 600)), under: window)
        fake.add(
            node("AXStaticText", value: .string("Welcome"), frame: rect(windowX + 10, 110, 200, 20)),
            under: group)
        let save = fake.add(node("AXButton", "Save", frame: rect(windowX + saveX, 140, 80, 24)), under: group)
        let name = fake.add(
            node("AXTextField", "Name", value: .string(typed), frame: rect(windowX + 10, 200, 200, 24)),
            under: group)
        fake.update(name) { $0.valueSettable = true }
        let password = fake.add(
            node(
                "AXSecureTextField", "Password", value: .string(secret),
                frame: rect(windowX + 10, 240, 200, 24)),
            under: group)
        return Form(fake: fake, window: window, group: group, save: save, name: name, password: password)
    }

    func run(_ fake: FakeAXBackend) -> [Element] {
        ObservationRows.elements(from: Walker.walk(pid: 4242, backend: fake).rows)
    }

    /// Label (or first value) → fingerprint, for rows that have one.
    func byLabel(_ elements: [Element]) -> [String: String] {
        var map: [String: String] = [:]
        for element in elements {
            if let key = element.label ?? element.value { map[key] = element.fingerprint }
        }
        return map
    }

    // MARK: Stability

    @Test func sameTreeWalkedTwiceGivesSameFingerprintsAndRefsWhileGenAdvances() {
        var counter = GenCounter()
        let tree = form()
        let first = (counter.next(), run(tree.fake))
        let second = (counter.next(), run(tree.fake))
        #expect(second.0 == first.0 + 1)
        #expect(first.1.map(\.fingerprint) == second.1.map(\.fingerprint))
        #expect(first.1.map(\.ref) == (1...first.1.count).map { "e\($0)" })
        #expect(first.1.map(\.ref) == second.1.map(\.ref))
        #expect(Set(first.1.map(\.fingerprint)).count == first.1.count)
    }

    @Test func elementsPassTheSchema() throws {
        var message = try HCMessage.decode(line: Data(contentsOf: Self.fixture))
        guard case .observation(var body) = message.body else {
            throw HCProtocolError(stage: .model, keyword: "test")
        }
        body.elements = run(form().fake)
        message.body = .observation(body)
        let text = try #require(String(data: try message.encodeCanonical(), encoding: .utf8))
        #expect(!text.contains("SENTINEL"))
    }

    @Test func moveOfTwoPixelsKeepsAndFiftyChanges() {
        let base = byLabel(run(form(saveX: 100).fake))["Save"]
        #expect(byLabel(run(form(saveX: 102).fake))["Save"] == base)
        #expect(byLabel(run(form(saveX: 150).fake))["Save"] != base)
    }

    @Test func movingTheWindowKeepsEveryFingerprint() {
        #expect(
            run(form(windowX: 100).fake).map(\.fingerprint) == run(form(windowX: 517).fake).map(\.fingerprint)
        )
    }

    @Test func walkedLabelChangeChangesTheFingerprint() {
        let tree = form()
        let before = run(tree.fake).map(\.fingerprint)
        tree.fake.update(tree.save) { $0.title = "Save draft" }
        let after = run(tree.fake).map(\.fingerprint)
        #expect(before[2] != after[2])
        #expect(
            before.enumerated().filter { $0.offset != 2 }.map(\.element)
                == after.enumerated().filter { $0.offset != 2 }.map(\.element))
    }

    @Test func typingIntoAnEditableFieldKeepsItsFingerprint() {
        let empty = run(form(typed: "").fake)
        let typed = run(form(typed: "Ada Lovelace").fake)
        #expect(typed.first { $0.label == "Name" }?.value == "Ada Lovelace")
        #expect(empty.map(\.fingerprint) == typed.map(\.fingerprint))
    }

    @Test func secureValueChangeKeepsTheFingerprintAndIsNeverRead() {
        let first = form(secret: "SENTINEL-1")
        let second = form(secret: "SENTINEL-2")
        #expect(run(first.fake).map(\.fingerprint) == run(second.fake).map(\.fingerprint))
        #expect(!first.fake.requested(.value, at: first.password))
        #expect(!second.fake.requested(.value, at: second.password))
    }

    // MARK: Path

    @Test func rowsRecordTheirPathFromTheWindowsFirstChild() {
        let tree = form()
        let rows = Walker.walk(pid: 4242, backend: tree.fake).rows
        #expect(
            rows.map(\.axPath) == [
                [],
                [AXPathStep(role: "AXGroup", index: 0), AXPathStep(role: "AXStaticText", index: 0)],
                [AXPathStep(role: "AXGroup", index: 0), AXPathStep(role: "AXButton", index: 0)],
                [AXPathStep(role: "AXGroup", index: 0), AXPathStep(role: "AXTextField", index: 0)],
                [AXPathStep(role: "AXGroup", index: 0), AXPathStep(role: "AXSecureTextField", index: 0)],
            ])
    }

    @Test func insertingADifferentRoleSiblingKeepsFingerprints() {
        let tree = form()
        let before = byLabel(run(tree.fake))
        let link = tree.fake.add(node("AXLink", "Help", frame: rect(500, 500, 40, 20)), under: tree.group)
        tree.fake.update(tree.group) { $0.children.insert(link, at: 0) }
        tree.fake.update(tree.group) { $0.children.removeLast() }
        let after = byLabel(run(tree.fake))
        for key in ["Welcome", "Save", "Name", "Password"] {
            #expect(after[key] == before[key], "\(key)")
        }
    }

    @Test func walkedSameRoleSiblingBeforeChangesTheFingerprint() {
        let tree = form()
        let before = byLabel(run(tree.fake))["Save"]
        let other = tree.fake.add(
            node("AXButton", "Cancel", frame: rect(500, 500, 40, 20)), under: tree.group)
        tree.fake.update(tree.group) {
            $0.children.removeLast()
            $0.children.insert(other, at: 0)
        }
        #expect(byLabel(run(tree.fake))["Save"] != before)
    }

    @Test func unknownRoleAndDuplicateSiblingsCountUnderTheSentinel() {
        let fake = FakeAXBackend()
        let window = fake.add(node("AXWindow", frame: rect(0, 0, 400, 400)))
        let unknown = fake.add(node("AXButton", "Broken"), under: window)
        fake.inject(.throw, .role, at: unknown)
        let button = fake.add(node("AXButton", "Real", frame: rect(10, 10, 40, 20)), under: window)
        fake.link(button, under: window)
        fake.add(node("AXButton", "After", frame: rect(10, 40, 40, 20)), under: window)
        let rows = Walker.walk(pid: 4242, backend: fake).rows
        // The broken sibling (role read threw) counts as "?#0" and the duplicate reference as "?#1", so
        // neither shifts the buttons: "Real" is AXButton#0 and "After" AXButton#1 (not #2 or #3).
        #expect(
            rows.map(\.axPath) == [
                [],
                [AXPathStep(role: "AXButton", index: 0)],
                [AXPathStep(role: "AXButton", index: 1)],
            ])
    }

    @Test func duplicateThenEmptyRoleContainerGetTheRightIndices() {
        let fake = FakeAXBackend()
        let window = fake.add(node("AXWindow", "W", frame: rect(0, 0, 400, 400)))
        let first = fake.add(node("AXButton", "First", frame: rect(10, 10, 40, 20)), under: window)
        fake.link(first, under: window)
        let empty = fake.add(node("", frame: rect(0, 50, 400, 100)), under: window)
        fake.add(node("AXButton", "Inner", frame: rect(10, 60, 40, 20)), under: empty)
        let odd = fake.add(node("AXGroup"), under: window)
        fake.update(odd) { $0.raw[.role] = .bool(true) }
        fake.add(node("AXButton", "Last", frame: rect(10, 200, 40, 20)), under: window)
        let rows = Walker.walk(pid: 4242, backend: fake).rows
        let paths = Dictionary(
            uniqueKeysWithValues: rows.compactMap { row in row.label.map { ($0, row.axPath) } })
        // The duplicate counts as "?#0" and the non-string role as "?#1"; the empty role was read as a
        // string, so it is the wire role AXUnknown (its row and its children's paths agree).
        #expect(paths["First"] == [AXPathStep(role: "AXButton", index: 0)])
        #expect(
            paths["Inner"] == [
                AXPathStep(role: "AXUnknown", index: 0), AXPathStep(role: "AXButton", index: 0),
            ])
        #expect(paths["Last"] == [AXPathStep(role: "AXButton", index: 1)])
        #expect(
            rows.contains { $0.role == "AXUnknown" && $0.axPath == [AXPathStep(role: "AXUnknown", index: 0)] }
        )
    }

    @Test func raisingAnotherWindowKeepsFingerprints() {
        let tree = form()
        let other = tree.fake.add(node("AXWindow", "Other", frame: rect(0, 0, 300, 300)))
        tree.fake.add(node("AXButton", "Elsewhere", frame: rect(20, 20, 60, 20)), under: other)
        let before = byLabel(run(tree.fake))
        tree.fake.windows = [other, tree.window]
        let after = byLabel(run(tree.fake))
        #expect(before == after)
        #expect(before.count == 7)
    }

    // MARK: Windows

    /// Two windows of one app with the same layout (two Mail drafts), titled `first` and `second`.
    func twinWindows(_ first: String?, _ second: String?) -> FakeAXBackend {
        let fake = FakeAXBackend()
        for title in [first, second] {
            let window = fake.add(node("AXWindow", title, frame: rect(100, 100, 600, 400)))
            fake.add(node("AXButton", "Send", frame: rect(110, 110, 60, 24)), under: window)
        }
        return fake
    }

    @Test func twinWindowsWithDifferentTitlesGetDistinctFingerprints() {
        let elements = run(twinWindows("Draft to Ada", "Draft to Bob"))
        let sends = elements.filter { $0.label == "Send" }
        #expect(sends.count == 2)
        #expect(Set(sends.map(\.fingerprint)).count == 2)
        #expect(Set(elements.map(\.fingerprint)).count == elements.count)
        let rows = Walker.walk(pid: 4242, backend: twinWindows("Draft to Ada", "Draft to Bob")).rows
        #expect(rows.map(\.windowTitle) == ["Draft to Ada", "Draft to Ada", "Draft to Bob", "Draft to Bob"])
    }

    @Test func renamingAWindowChangesItsFingerprints() {
        // Fail-safe: a renamed document's elements look stale and are re-observed (ADR 0008).
        let before = run(twinWindows("Untitled", "Other")).map(\.fingerprint)
        let after = run(twinWindows("Report", "Other")).map(\.fingerprint)
        #expect(before[1] != after[1])
        #expect(before[3] == after[3])
    }

    @Test func twinWindowsWithIdenticalTitlesAreTheDocumentedResidual() {
        // ADR 0008 residual: identical title, layout and path give identical fingerprints, so an echoed
        // fingerprint can't tell them apart; F049/F058 must refuse an ambiguous target.
        let sends = run(twinWindows("Untitled", "Untitled")).filter { $0.label == "Send" }
        #expect(sends.count == 2)
        #expect(sends[0].fingerprint == sends[1].fingerprint)
        #expect(sends[0].ref != sends[1].ref)
    }

    // MARK: Frames

    @Test func rowsRecordFramePresenceAndTheWindowOrigin() {
        let fake = FakeAXBackend()
        let window = fake.add(node("AXWindow", frame: rect(300, 200, 400, 400)))
        fake.add(node("AXButton", "No frame"), under: window)
        fake.add(node("AXButton", "Framed", frame: rect(310, 220, 40, 20)), under: window)
        let rows = Walker.walk(pid: 4242, backend: fake).rows
        #expect(rows.map(\.framePresent) == [true, false, true])
        #expect(rows.allSatisfy { $0.windowOrigin == WalkPoint(x: 300, y: 200) })
        let inputs = rows.map(FingerprintInput.init(row:))
        #expect(inputs[0].frame == WalkFrame(x: 0, y: 0, w: 400, h: 400))
        #expect(inputs[1].frame == nil)
        #expect(inputs[2].frame == WalkFrame(x: 10, y: 20, w: 40, h: 20))
    }

    // MARK: Lists

    /// Window > table with visible rows; each unlabelled row > cell > static text `names[i]`.
    func table(_ names: [String]) -> FakeAXBackend {
        let fake = FakeAXBackend()
        let window = fake.add(node("AXWindow", frame: rect(0, 0, 400, 400)))
        let table = fake.add(node("AXTable", "People", frame: rect(0, 0, 300, 300)), under: window)
        var rows: [Int] = []
        for (index, name) in names.enumerated() {
            let y = 30 * Double(index)
            let row = fake.add(node("AXRow", frame: rect(0, y, 300, 30)), under: table)
            let cell = fake.add(node("AXCell", frame: rect(0, y, 300, 30)), under: row)
            fake.add(node("AXStaticText", value: .string(name), frame: rect(4, y + 4, 200, 20)), under: cell)
            rows.append(row)
        }
        fake.update(table) { $0.visibleRows = rows }
        return fake
    }

    @Test func resortingNonEditableRowsChangesTheirFingerprints() {
        let sorted = run(table(["Alice", "Bob", "Carol"]))
        let resorted = run(table(["Carol", "Bob", "Alice"]))
        func rowPrints(_ elements: [Element]) -> [String] {
            elements.filter { $0.role == "AXRow" }.map(\.fingerprint)
        }
        #expect(rowPrints(sorted).count == 3)
        #expect(rowPrints(sorted)[0] != rowPrints(resorted)[0])
        #expect(rowPrints(sorted)[2] != rowPrints(resorted)[2])
        #expect(rowPrints(sorted)[1] == rowPrints(resorted)[1])
        let cells = { (elements: [Element]) in elements.filter { $0.role == "AXCell" }.map(\.fingerprint) }
        #expect(cells(sorted)[0] != cells(resorted)[0])
    }

    @Test func unlabelledRowsTakeTheirFirstDescendantText() {
        let rows = Walker.walk(pid: 4242, backend: table(["Alice", "Bob"])).rows
        #expect(rows.filter { $0.role == "AXRow" }.map(\.childText) == ["Alice", "Bob"])
        #expect(rows.filter { $0.role == "AXCell" }.map(\.childText) == ["Alice", "Bob"])
        #expect(rows.filter { $0.role == "AXTable" }.allSatisfy { $0.childText == nil })
    }

    @Test func offscreenInsertionThatKeepsTheVisibleListKeepsFingerprints() {
        // No visible-rows support: the walker keeps children whose frame meets the scroll viewport.
        func list(extra: Bool) -> FakeAXBackend {
            let fake = FakeAXBackend()
            let window = fake.add(node("AXWindow", frame: rect(0, 0, 400, 1_000)))
            let scroll = fake.add(node("AXScrollArea", frame: rect(0, 100, 300, 120)), under: window)
            let list = fake.add(node("AXList", "Inbox", frame: rect(0, 0, 300, 600)), under: scroll)
            if extra {
                fake.add(node("AXButton", "Hidden", frame: rect(0, 0, 300, 30)), under: list)
            }
            for (index, name) in ["One", "Two", "Three"].enumerated() {
                let y = 100 + 30 * Double(index)
                fake.add(node("AXButton", name, frame: rect(0, y, 300, 30)), under: list)
            }
            return fake
        }
        let before = byLabel(run(list(extra: false)))
        let after = byLabel(run(list(extra: true)))
        #expect(after["Hidden"] == nil)
        for key in ["One", "Two", "Three"] {
            #expect(before[key] != nil)
            #expect(after[key] == before[key], "\(key)")
        }
    }
}
