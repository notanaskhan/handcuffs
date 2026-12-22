import Foundation
import HCAccess
import HCAccessTestSupport
import Testing

/// chrome-task: the app's focused element is never lost to the row cap. While it hasn't been emitted, other
/// rows fill at most `maxRows - 1`; past that the walk keeps looking (within budget, visits and depth) and
/// emits only the focused row, then stops.
extension HCAccessWalkTests {
    /// A window of `count` buttons, then an unlabelled text field after a static text "Email".
    static func buttonsThenField(_ count: Int) -> (FakeAXBackend, field: Int) {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow", title: "W"))
        for index in 0..<count { fake.add(element("AXButton", title: "B\(index)"), under: window) }
        let group = fake.add(element("AXGroup"), under: window)
        fake.add(element("AXStaticText", value: .string("Email")), under: group)
        let field = fake.add(element("AXTextField", value: .string("me")), under: group)
        fake.add(element("AXButton", title: "Last"), under: window)
        return (fake, field)
    }

    /// An element no walk reaches (not a window, nobody's child).
    static func orphan(in fake: FakeAXBackend) -> Int {
        let index = fake.add(element("AXButton", title: "Elsewhere"))
        fake.windows.removeLast()
        return index
    }

    static func limit(_ rows: Int) -> WalkLimits {
        var limits = WalkLimits()
        limits.maxRows = rows
        return limits
    }

    @Test func aFocusedElementPastTheCapIsStillEmittedAndFlagged() throws {
        let (fake, field) = Self.buttonsThenField(10)
        fake.appFocused = field
        let result = walk(fake, limits: Self.limit(5))
        #expect(result.rows.count == 5)
        #expect(result.rows.map { $0.label ?? $0.value } == ["W", "B0", "B1", "B2", "me"])
        #expect(result.rows.last?.flags.contains(.focused) == true)
        #expect(result.truncated)
        #expect(result.reason == .cap)
        // The walk stopped once the focused row was out: the button after it was never read.
        let last = try #require(fake.index(ofTitle: "Last"))
        #expect(!fake.requests.contains { $0.index == last })
    }

    @Test func theFocusedRowKeepsItsIdentityWhenFoundPastTheCap() throws {
        let (fake, field) = Self.buttonsThenField(10)
        fake.appFocused = field
        let capped = try #require(walk(fake, limits: Self.limit(5)).rows.last)
        let (full, fullField) = Self.buttonsThenField(10)
        full.appFocused = fullField
        let whole = try #require(walk(full).rows.first { $0.flags.contains(.focused) })
        #expect(capped.near == "Email")
        #expect(Self.identity(capped) == Self.identity(whole))
    }

    @Test func aFocusedElementNeverFoundLeavesOneRowUnused() {
        let (fake, _) = Self.buttonsThenField(10)
        fake.appFocused = Self.orphan(in: fake)
        let result = walk(fake, limits: Self.limit(5))
        #expect(result.rows.count == 4)
        #expect(result.truncated)
        #expect(result.reason == .cap)
        #expect(!result.rows.contains { $0.flags.contains(.focused) })
    }

    @Test func aFocusedElementEmittedEarlyGivesTheFullCapBack() {
        let (fake, _) = Self.buttonsThenField(10)
        fake.appFocused = 1  // B0
        let result = walk(fake, limits: Self.limit(5))
        #expect(result.rows.map(\.label) == ["W", "B0", "B1", "B2", "B3"])
        #expect(result.rows[1].flags.contains(.focused))
        #expect(result.truncated)
    }

    @Test func withoutAFocusedElementTheCapIsUnchanged() {
        let (fake, _) = Self.buttonsThenField(10)
        let result = walk(fake, limits: Self.limit(5))
        #expect(result.rows.map(\.label) == ["W", "B0", "B1", "B2", "B3"])
        #expect(result.truncated)
        #expect(result.reason == .cap)
    }

    /// The search past the cap still honours the budget: it stops with `.budget`, never over the cap.
    @Test func theSearchForFocusPastTheCapStopsOnTheBudget() {
        let (fake, _) = Self.buttonsThenField(50)
        fake.appFocused = Self.orphan(in: fake)
        let clock = FakeClock()
        fake.onCall = { _ in clock.advance(by: .milliseconds(1)) }
        let result = Walker.walk(pid: 4242, backend: fake, limits: Self.limit(5), clock: clock)
        #expect(result.rows.count == 4)
        #expect(result.reason == .budget)
    }
}

extension FakeAXBackend {
    /// The index of the first element with this title.
    func index(ofTitle title: String) -> Int? {
        elements.firstIndex { $0.title == title }
    }
}
