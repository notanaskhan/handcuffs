import HCAccess
import Testing

extension HCAccessWalkTests {
    /// A window (one row) plus `buttons` labelled buttons.
    private func wide(_ buttons: Int) -> FakeAXBackend {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow"))
        for index in 0..<buttons {
            fake.add(element("AXButton", title: "b\(index)"), under: window)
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
        #expect(touched.count <= 402)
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
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow"))
        for _ in 0..<6_000 {
            fake.add(element("AXGroup"), under: window)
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

    @Test func textCapLeavesExactlyTwoThousandAlone() throws {
        let (fake, _) = groupOf([element("AXTextField", title: emoji(2_000), value: .string(emoji(2_000)))])
        let row = try #require(walk(fake).rows.last)
        #expect(row.label == emoji(2_000))
        #expect(row.value == emoji(2_000))
    }
}
