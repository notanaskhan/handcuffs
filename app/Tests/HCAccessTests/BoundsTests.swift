import HCAccess
import HCAccessTestSupport
import Testing

extension HCAccessWalkTests {
    /// A window (one row) plus `buttons` labelled buttons. F023: the buttons sit in unlabelled groups of
    /// 100 (no rows of their own) so no node passes the 200-child cap and only the row cap is tested.
    private func wide(_ buttons: Int) -> FakeAXBackend {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow"))
        var group = window
        for index in 0..<buttons {
            if index % 100 == 0 { group = fake.add(element("AXGroup"), under: window) }
            fake.add(element("AXButton", title: "b\(index)"), under: group)
        }
        return fake
    }

    @Test func capFiveHundredElementsGivesFourHundredRowsTruncated() {
        let result = walk(wide(499))
        #expect(result.rows.count == 400)
        #expect(result.truncated)
        #expect(result.rows.last?.label == "b398")
    }

    @Test func capExactlyFourHundredRowsIsNotTruncated() {
        let result = walk(wide(399))
        #expect(result.rows.count == 400)
        #expect(!result.truncated)
    }

    @Test func capFourHundredAndOneRowsIsTruncated() {
        let result = walk(wide(400))
        #expect(result.rows.count == 400)
        #expect(result.truncated)
    }

    @Test func capStopsReadingAfterTheLimit() {
        let fake = wide(499)
        _ = walk(fake)
        let touched = Set(fake.requests.map(\.index))
        // F023: plus the 4 unlabelled groups the first 400 buttons sit in (see `wide`).
        #expect(touched.count <= 402 + 4)
    }

    @Test func deepChainOfTenThousandStopsAtDepthLimit() {
        let fake = FakeAXBackend()
        var parent = fake.add(element("AXWindow"))
        for index in 0..<10_000 {
            parent = fake.add(element("AXButton", title: "d\(index)"), under: parent)
        }
        let result = walk(fake)
        #expect(result.truncated)
        #expect(result.rows.count == 64)
        #expect(result.errors == 0)
    }

    @Test func cycleTerminates() {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow", title: "W"))
        let first = fake.add(element("AXGroup", title: "G"), under: window)
        let second = fake.add(element("AXButton", title: "B"), under: first)
        fake.link(window, under: second)
        fake.link(first, under: first)
        let result = walk(fake)
        #expect(result.rows.map(\.label) == ["W", "G", "B"])
        #expect(result.errors == 0)
    }

    @Test func cycleWithDuplicateWindowsVisitsOnce() {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow", title: "W"))
        fake.windows.append(window)
        #expect(walk(fake).rows.count == 1)
    }

    @Test func visitLimitTruncates() {
        // 6,000 unlabelled groups are visited but not emitted; the visit bound stops the walk.
        // F023: spread over 30 groups of 200 so no node passes the 200-child cap.
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow"))
        for _ in 0..<30 {
            let outer = fake.add(element("AXGroup"), under: window)
            for _ in 0..<200 {
                fake.add(element("AXGroup"), under: outer)
            }
        }
        fake.add(element("AXButton", title: "Late"), under: window)
        let result = walk(fake)
        #expect(result.truncated)
        #expect(result.rows.map(\.role) == ["AXWindow"])
        let visited = Set(fake.requests.filter { $0.attr == .role }.map(\.index))
        #expect(visited.count == 5_000)
    }

    @Test func customLimitsApply() {
        var limits = WalkLimits()
        limits.maxRows = 3
        let result = walk(wide(5), limits: limits)
        #expect(result.rows.count == 3)
        #expect(result.truncated)
    }

    @Test func textCapLabelFiveThousandCharacters() throws {
        let (fake, _) = groupOf([element("AXButton", title: String(repeating: "x", count: 5_000))])
        let label = try #require(walk(fake).rows.last?.label)
        #expect(label.unicodeScalars.count == 2_000)
    }

    @Test func textCapCountsUnicodeScalarsWithEmoji() throws {
        let (fake, _) = groupOf([
            element("AXStaticText", title: emoji(5_000), value: .string(emoji(2_001))),
            element("AXButton"),
        ])
        let rows = walk(fake).rows
        let text = rows[rows.count - 2]
        #expect(text.label?.unicodeScalars.count == 2_000)
        #expect(text.label?.utf16.count == 4_000)
        #expect(text.value?.unicodeScalars.count == 2_000)
        #expect(rows.last?.near?.unicodeScalars.count == 2_000)
    }

    /// Combining marks: 1500 × "e\u{301}" is 3000 scalars but 1500 Characters. A scalar cap keeps
    /// exactly 2000 scalars (1000 Characters); a Character cap would keep 4000 scalars.
    @Test func textCapCountsScalarsNotCharactersWithCombiningMarks() throws {
        let marked = String(repeating: "e\u{301}", count: 1_500)
        let (fake, _) = groupOf([
            element("AXStaticText", title: marked, value: .string(marked)), element("AXButton"),
        ])
        let rows = walk(fake).rows
        let text = rows[rows.count - 2]
        for field in [text.label, text.value, rows.last?.near] {
            let capped = try #require(field)
            #expect(capped.unicodeScalars.count == 2_000)
            #expect(capped.count == 1_000)
        }
    }

    /// ZWJ family emoji: 7 scalars per Character. 400 of them (2800 scalars) cap to 2000 scalars,
    /// which splits a sequence; a grapheme-based cap could not produce that count.
    @Test func textCapCountsScalarsWithZWJSequences() throws {
        let family = "\u{1F468}\u{200D}\u{1F469}\u{200D}\u{1F467}\u{200D}\u{1F466}"
        let long = String(repeating: family, count: 400)
        let (fake, _) = groupOf([element("AXTextField", title: long, value: .string(long))])
        let row = try #require(walk(fake).rows.last)
        for field in [row.label, row.value] {
            let capped = try #require(field)
            #expect(capped.unicodeScalars.count == 2_000)
            #expect(Array(capped.unicodeScalars.prefix(14)) == Array((family + family).unicodeScalars))
        }
    }

    @Test func textCapLeavesExactlyTwoThousandAlone() throws {
        let (fake, _) = groupOf([element("AXTextField", title: emoji(2_000), value: .string(emoji(2_000)))])
        let row = try #require(walk(fake).rows.last)
        #expect(row.label == emoji(2_000))
        #expect(row.value == emoji(2_000))
    }
}
