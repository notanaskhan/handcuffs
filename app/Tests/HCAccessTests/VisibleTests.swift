import Foundation
import HCAccess
import HCAccessTestSupport
import Testing

/// A window > scroll area > `role` container whose `count` rows sit 30 pt apart from y = 0, each holding
/// one static text. The scroll area shows `viewport` (in the same coordinates).
struct ScrolledList {
    let fake = FakeAXBackend()
    let window: Int
    let scroll: Int
    let container: Int
    var rows: [Int] = []
    var texts: [Int] = []

    init(role: String, count: Int, viewport: AXRect, windowFrame: AXRect? = nil, scrollArea: Bool = true) {
        window = fake.add(
            element("AXWindow", frame: windowFrame ?? AXRect(x: 0, y: 0, width: 2_000, height: 1_000_000)))
        scroll = scrollArea ? fake.add(element("AXScrollArea", frame: viewport), under: window) : window
        container = fake.add(
            element(
                role, description: "List", frame: AXRect(x: 0, y: 0, width: 300, height: 30.0 * Double(count))
            ),
            under: scroll)
        for index in 0..<count {
            let row = fake.add(
                element("AXRow", frame: AXRect(x: 0, y: 30 * Double(index), width: 300, height: 30)),
                under: container)
            rows.append(row)
            texts.append(fake.add(element("AXStaticText", value: .string("r\(index)")), under: row))
        }
    }

    /// Rows `range` reported as visible through `attr`.
    func report(_ range: Range<Int>, as attr: AXAttr) {
        let visible = range.map { rows[$0] }
        fake.update(container) {
            if attr == .visibleRows { $0.visibleRows = visible } else { $0.visibleChildren = visible }
        }
    }

    func values(_ result: WalkResult) -> [String] {
        result.rows.compactMap { $0.role == "AXStaticText" ? $0.value : nil }
    }
}

extension HCAccessBudgetTests {
    /// Notes-like: 1,000 rows, 20 visible → 20 rows, and no read of any of the other 980 or their cells.
    @Test(arguments: ["AXTable", "AXOutline"])
    func onlyVisibleRowsAreWalked(_ role: String) {
        let list = ScrolledList(
            role: role, count: 1_000, viewport: AXRect(x: 0, y: 15_000, width: 300, height: 600))
        list.report(500..<520, as: .visibleRows)
        let result = walk(list.fake)
        #expect(result.rows.filter { $0.role == "AXRow" }.count == 20)
        #expect(list.values(result) == (500..<520).map { "r\($0)" })
        let hidden = Set(
            list.rows.indices.filter { !(500..<520).contains($0) }.flatMap {
                [list.rows[$0], list.texts[$0]]
            })
        #expect(hidden.count == 1_960)
        #expect(list.fake.readIndices.isDisjoint(with: hidden))
        #expect(!list.fake.requested(.children, at: list.container))
        #expect(!result.truncated)
    }

    @Test func tableHeaderIsWalkedAndColumnsNeverWalkTheirCells() {
        let list = ScrolledList(
            role: "AXTable", count: 1_000, viewport: AXRect(x: 0, y: 0, width: 300, height: 600))
        let fake = list.fake
        let header = fake.add(element("AXGroup"), under: list.window)
        let title = fake.add(element("AXButton", title: "Name"), under: header)
        let column = fake.add(
            element("AXColumn", frame: AXRect(x: 0, y: 0, width: 300, height: 30_000)), under: list.container)
        let columnHeader = fake.add(element("AXButton", title: "Col"), under: list.window)
        let cells = (0..<1_000).map { fake.add(element("AXCell", title: "c\($0)"), under: column) }
        fake.update(list.container) { $0.header = header }
        fake.update(column) { $0.header = columnHeader }
        list.report(0..<20, as: .visibleRows)
        let visible = walk(fake)
        #expect(visible.rows.contains { $0.label == "Name" })
        #expect(fake.readIndices.contains(title))
        #expect(!fake.readIndices.contains(column))
        // Fallback (no visible rows): the column is a candidate, but only its header is walked.
        let fallback = ScrolledList(
            role: "AXTable", count: 0, viewport: AXRect(x: 0, y: 0, width: 300, height: 600))
        let col = fallback.fake.add(
            element("AXColumn", frame: AXRect(x: 0, y: 0, width: 300, height: 30_000)),
            under: fallback.container)
        let colHeader = fallback.fake.add(element("AXButton", title: "Col"), under: fallback.window)
        let colCells = (0..<1_000).map { fallback.fake.add(element("AXCell", title: "c\($0)"), under: col) }
        fallback.fake.update(col) { $0.header = colHeader }
        let result = walk(fallback.fake)
        #expect(result.rows.contains { $0.label == "Col" })
        #expect(fallback.fake.readIndices.isDisjoint(with: Set(colCells)))
        #expect(!fallback.fake.requested(.children, at: col))
        #expect(fake.readIndices.isDisjoint(with: Set(cells)))
    }

    @Test(arguments: ["AXList", "AXGrid"])
    func listsPreferVisibleChildrenThenVisibleRows(_ role: String) {
        let list = ScrolledList(role: role, count: 50, viewport: AXRect(x: 0, y: 0, width: 300, height: 600))
        list.report(2..<4, as: .visibleChildren)
        list.report(10..<12, as: .visibleRows)
        #expect(list.values(walk(list.fake)) == ["r2", "r3"])
        #expect(!list.fake.requested(.visibleRows, at: list.container))
        let rowsOnly = ScrolledList(
            role: role, count: 50, viewport: AXRect(x: 0, y: 0, width: 300, height: 600))
        rowsOnly.report(10..<12, as: .visibleRows)
        #expect(rowsOnly.values(walk(rowsOnly.fake)) == ["r10", "r11"])
        #expect(rowsOnly.fake.requested(.visibleChildren, at: rowsOnly.container))
    }

    @Test func fallbackKeepsOnlyRowsInsideTheScrollAreaAndReadsItsFrameOnce() {
        let list = ScrolledList(
            role: "AXTable", count: 50, viewport: AXRect(x: 0, y: 100, width: 300, height: 200))
        let result = walk(list.fake)
        // Rows 3...9 overlap y 100..<300 (row 3 spans 90..<120, row 9 spans 270..<300).
        #expect(list.values(result) == (3...9).map { "r\($0)" })
        #expect(list.fake.readIndices.isDisjoint(with: Set(list.texts[10...])))
        #expect(list.fake.calls.filter { $0 == .read(list.scroll, .position) }.count == 1)
        #expect(!result.truncated)
    }

    @Test func fallbackWithoutAScrollAreaUsesTheWindowFrame() {
        let list = ScrolledList(
            role: "AXOutline", count: 50, viewport: .init(x: 0, y: 0, width: 0, height: 0),
            windowFrame: AXRect(x: 0, y: 0, width: 800, height: 95), scrollArea: false)
        #expect(list.values(walk(list.fake)) == ["r0", "r1", "r2", "r3"])
    }

    @Test func fallbackSkipsAndCountsCandidatesWithoutAFrame() {
        let list = ScrolledList(
            role: "AXList", count: 10, viewport: AXRect(x: 0, y: 0, width: 300, height: 600))
        list.fake.update(list.rows[1]) { $0.frame = nil }
        list.fake.inject(.throw, .position, at: list.rows[2])
        let result = walk(list.fake)
        #expect(list.values(result) == ["r0"] + (3..<10).map { "r\($0)" })
        #expect(result.unframedSkipped == 2)
        #expect(result.errors == 1)
        #expect(!list.fake.readIndices.contains(list.texts[1]))
    }

    @Test func visibleRowsFailureFallsBackAndTimeoutStops() {
        let list = ScrolledList(
            role: "AXTable", count: 10, viewport: AXRect(x: 0, y: 0, width: 300, height: 60))
        list.fake.update(list.container) { $0.visibleRows = [list.rows[5]] }
        list.fake.inject(.throw, .visibleRows, at: list.container)
        let result = walk(list.fake)
        #expect(list.values(result) == ["r0", "r1"])
        #expect(result.errors == 1)
        let hung = ScrolledList(
            role: "AXTable", count: 10, viewport: AXRect(x: 0, y: 0, width: 300, height: 60))
        hung.fake.inject(.timeout, .visibleRows, at: hung.container)
        let stopped = walk(hung.fake)
        #expect(stopped.reason == .timeout)
        #expect(!hung.fake.requested(.children, at: hung.container))
    }

    /// Rev 2 item 6: scrolled to row 500, none of the first 200 candidates intersect → truncated, cap.
    @Test func fallbackScrolledPastTheChildCapIsTruncated() {
        let list = ScrolledList(
            role: "AXList", count: 1_000, viewport: AXRect(x: 0, y: 15_000, width: 300, height: 600))
        let result = walk(list.fake)
        #expect(list.values(result).isEmpty)
        #expect(result.truncated)
        #expect(result.reason == .cap)
        #expect(list.fake.calls.contains(.values(list.container, .children, max: 200)))
        #expect(list.fake.readIndices.isDisjoint(with: Set(list.rows[200...])))
    }

    /// Rev 2.1: a cut at 200 is always flagged, even when visible children come before it.
    @Test func childCutAtTwoHundredIsAlwaysFlagged() {
        let list = ScrolledList(
            role: "AXList", count: 10_000, viewport: AXRect(x: 0, y: 4_500, width: 300, height: 3_000))
        let result = walk(list.fake)
        // Visible rows are 150..<250; only the first 200 children are candidates.
        #expect(list.values(result) == (150..<200).map { "r\($0)" })
        #expect(result.truncated)
        #expect(result.reason == .cap)
        #expect(list.fake.readIndices.isDisjoint(with: Set(list.rows[200...])))
    }

    @Test func normalWalkTakesAtMostTwoHundredChildren() {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow"))
        for index in 0..<10_000 {
            fake.add(element("AXButton", title: "b\(index)"), under: window)
        }
        let result = walk(fake)
        #expect(fake.calls.contains(.values(window, .children, max: 200)))
        #expect(result.rows.count == 201)
        #expect(result.truncated)
        #expect(result.reason == .cap)
        #expect(fake.readIndices.max() == 200)
    }

    @Test func exactlyTwoHundredChildrenIsNotTruncated() {
        let result = walk(Self.buttons(200))
        #expect(result.rows.count == 201)
        #expect(!result.truncated)
    }

    @Test func fallbackCandidatesCountTowardTheVisitCap() {
        var limits = WalkLimits()
        limits.maxVisits = 20
        let list = ScrolledList(
            role: "AXList", count: 100, viewport: AXRect(x: 0, y: 0, width: 300, height: 30_000))
        let result = walk(list.fake, limits: limits)
        #expect(result.reason == .visitCap)
        #expect(list.fake.readIndices.count < 25)
    }

    @Test func duplicateAndRejectedChildrenCountTowardTheVisitCap() {
        var limits = WalkLimits()
        limits.maxVisits = 50
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow"))
        let button = fake.add(element("AXButton", title: "Once"), under: window)
        for _ in 0..<150 {
            fake.link(button, under: window)
        }
        let result = walk(fake, limits: limits)
        #expect(result.rows.map(\.label) == [nil, "Once"])
        #expect(result.truncated)
        #expect(result.reason == .visitCap)
    }

    @Test func rowCapAndDepthCapReportCap() {
        var limits = WalkLimits()
        limits.maxRows = 3
        let rows = walk(Self.buttons(5), limits: limits)
        #expect(rows.reason == .cap)
        limits = WalkLimits()
        limits.maxDepth = 2
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow"))
        let group = fake.add(element("AXGroup", title: "G"), under: window)
        fake.add(element("AXButton", title: "Deep"), under: group)
        let deep = walk(fake, limits: limits)
        #expect(deep.truncated)
        #expect(deep.reason == .cap)
    }
}
