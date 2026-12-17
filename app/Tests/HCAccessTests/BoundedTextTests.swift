import Foundation
import HCAccess
import HCAccessTestSupport
import Testing

/// F023 Rev 2 item 7: text is bounded at the backend (2,000 scalars) and the walker's cap is O(cap).
extension HCAccessBudgetTests {
    static let tenMB = String(repeating: "x", count: 10_000_000)

    @Test func tenMegabyteTitleIsReadBoundedAndCapped() throws {
        let (fake, indices) = groupOf([element("AXButton", title: Self.tenMB)])
        let row = try #require(walk(fake).rows.last)
        let label = try #require(row.label)
        #expect(label.unicodeScalars.count == 2_000)
        #expect(label.utf8.count <= 2_000)
        #expect(fake.boundedReads.contains { $0.index == indices[0] && $0.attr == .title })
        #expect(!fake.boundedReads.isEmpty)
        // Security review: role and subrole use a 64-scalar bound (a cut fails closed); text uses 2,000.
        let text = fake.boundedReads.filter { $0.attr != .role && $0.attr != .subrole }
        #expect(!text.isEmpty)
        #expect(text.allSatisfy { $0.maxScalars == 2_000 })
    }

    @Test func boundedReadKeepsTwoThousandEmojiScalars() throws {
        let (fake, _) = groupOf([element("AXStaticText", value: .string(emoji(5_000)))])
        let row = try #require(walk(fake).rows.last)
        #expect(row.value?.unicodeScalars.count == 2_000)
    }

    @Test func tenMegabyteValueAndDescriptionAreCapped() throws {
        let (fake, _) = groupOf([
            element("AXTextField", description: Self.tenMB, value: .string(Self.tenMB))
        ])
        fake.honorsTextBound = false
        let row = try #require(walk(fake).rows.last)
        #expect(row.label?.unicodeScalars.count == 2_000)
        #expect(row.value?.unicodeScalars.count == 2_000)
    }

    /// Best of 5: with the backend bound off, a 10 MB title costs about what a 10 KB title costs, so the
    /// walker's cap never scans the whole string. An O(n) cap would be ~1000× slower.
    @Test func walkerCapIsOrderCapNotOrderN() {
        func best(_ title: String) -> Double {
            let (fake, _) = groupOf([element("AXStaticText", title: title, value: .string(title))])
            fake.honorsTextBound = false
            var times: [Double] = []
            for _ in 0..<5 {
                let start = ContinuousClock.now
                _ = walk(fake)
                let spent = start.duration(to: .now)
                times.append(Double(spent.components.attoseconds) / 1e18 + Double(spent.components.seconds))
            }
            return times.min() ?? 0
        }
        let small = best(String(repeating: "x", count: 10_000))
        let large = best(Self.tenMB)
        #expect(large < small * 20 + 0.005, "10 MB: \(large) s, 10 KB: \(small) s")
    }
}
