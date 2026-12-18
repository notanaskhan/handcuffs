import Foundation
import HCAccess
import HCAccessTestSupport
import Testing

/// F023 budget, timeout and messaging-timeout tests. Fakes and a fake clock only.
@Suite struct HCAccessBudgetTests {
    /// A window holding `buttons` labelled buttons (under the 200-child cap).
    static func buttons(_ count: Int) -> FakeAXBackend {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow"))
        for index in 0..<count {
            fake.add(element("AXButton", title: "b\(index)"), under: window)
        }
        return fake
    }

    /// Walks with `fake` advancing `clock` by `cost(call, now)` before each call.
    static func timed(
        _ fake: FakeAXBackend, clock: FakeClock, limits: WalkLimits = WalkLimits(),
        cost: @escaping (FakeAXBackend.Call, Duration) -> Duration
    ) -> (WalkResult, starts: [Duration]) {
        var starts: [Duration] = []
        fake.onCall = { call in
            starts.append(clock.elapsed)
            clock.advance(by: cost(call, clock.elapsed))
        }
        let result = Walker.walk(pid: 4242, backend: fake, limits: limits, clock: clock)
        return (result, starts)
    }

    @Test func defaultsAreTheContractValues() {
        let limits = WalkLimits()
        #expect(limits.budget == .milliseconds(250))
        #expect(limits.callTimeout == 0.15)
        #expect(limits.maxChildren == 200)
        #expect(limits.maxRows == 400)
        #expect(limits.maxVisits == 5_000)
        #expect(limits.maxDepth == 64)
    }

    @Test func fiftyMsPerCallStopsOnceTheClockPassesTheBudgetNotBefore() {
        let clock = FakeClock()
        let (result, starts) = Self.timed(Self.buttons(100), clock: clock) { _, _ in ms(50) }
        #expect(result.truncated)
        #expect(result.reason == .budget)
        // Calls start at 0, 50, 100, 150, 200 ms; the check at 250 ms stops the walk.
        #expect(starts == [ms(0), ms(50), ms(100), ms(150), ms(200)])
        #expect(clock.elapsed >= ms(250) && clock.elapsed <= ms(300))
        #expect(result.walkMicros == 250_000)
        #expect(result.errors == 0)
    }

    @Test func noCallStartsAtOrAfterTheDeadline() {
        let clock = FakeClock()
        let (result, starts) = Self.timed(Self.buttons(150), clock: clock) { _, _ in ms(3) }
        #expect(result.reason == .budget)
        #expect(starts.allSatisfy { $0 < ms(250) })
        #expect(starts.count > 50)
        // Rows built before the deadline are kept, in order.
        #expect(result.rows.count > 2)
        #expect(result.rows.dropFirst().map(\.label) == (0..<(result.rows.count - 1)).map { "b\($0)" })
    }

    /// Rev 2 item 2: one 150 ms call starting at 240 ms → the walk ends by 400 ms (budget + one call).
    @Test func worstCaseIsTheBudgetPlusOneCall() {
        let clock = FakeClock()
        let (result, starts) = Self.timed(Self.buttons(150), clock: clock) { _, now in
            now == ms(240) ? ms(150) : ms(10)
        }
        #expect(starts.contains(ms(240)))
        #expect(result.truncated)
        #expect(result.reason == .budget)
        #expect(clock.elapsed == ms(390))
        #expect(clock.elapsed <= ms(400))
    }

    @Test func setTimeoutAndRootWindowsCountAgainstTheBudget() {
        let clock = FakeClock()
        let fake = Self.buttons(3)
        let (result, _) = Self.timed(fake, clock: clock) { call, _ in call.isSetTimeout ? ms(300) : .zero }
        #expect(fake.calls == [.setTimeout(FakeAXBackend.appIndex, 0.15)])
        #expect(result.reason == .budget)
        #expect(result.rows.isEmpty)
    }

    /// Evaluator FAIL on 5de49bc: one budget check must cover exactly one IPC call. A frame is two calls
    /// (position, size) and a list is two calls (count, copy); the budget is checked before each.
    @Test func budgetIsCheckedBetweenPositionAndSize() {
        let clock = FakeClock()
        let fake = Self.buttons(3)
        let (result, _) = Self.timed(fake, clock: clock) { call, _ in
            if case .read(_, .position) = call { ms(300) } else { .zero }
        }
        #expect(result.reason == .budget)
        #expect(fake.calls.last == .read(0, .position))
        #expect(clock.elapsed == ms(300))
    }

    @Test func budgetIsCheckedBetweenCountAndCopy() {
        let clock = FakeClock()
        let fake = Self.buttons(3)
        let (result, _) = Self.timed(fake, clock: clock) { call, _ in
            if case .count(0, .children) = call { ms(300) } else { .zero }
        }
        #expect(result.reason == .budget)
        #expect(fake.calls.last == .count(0, .children))
        #expect(!fake.calls.contains { if case .values = $0 { true } else { false } })
        let windows = Self.buttons(3)
        let (stopped, _) = Self.timed(windows, clock: FakeClock()) { call, _ in
            call == .windowCount ? ms(300) : .zero
        }
        #expect(stopped.reason == .budget)
        #expect(
            windows.calls == [.setTimeout(FakeAXBackend.appIndex, 0.15), .focusedElement, .windowCount])
    }

    /// Every backend call is one IPC call behind its own check, so with every call taking the full 150 ms
    /// timeout the walk still ends by budget + one call.
    @Test(arguments: ["notes_like", "web_like"])
    func everyCallTakingTheFullTimeoutEndsByBudgetPlusOneCall(_ tree: String) throws {
        let clock = FakeClock()
        let (result, starts) = Self.timed(try loadTree(tree), clock: clock) { _, _ in ms(150) }
        #expect(result.reason == .budget)
        #expect(starts.allSatisfy { $0 < ms(250) })
        #expect(clock.elapsed <= ms(400))
    }

    @Test func emptyListsSkipTheCopy() {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow", title: "W"))
        let result = walk(fake)
        #expect(result.rows.count == 1)
        #expect(fake.calls.contains(.count(window, .children)))
        #expect(!fake.calls.contains { if case .values = $0 { true } else { false } })
    }

    @Test func firstTimeoutStopsTheWalkWithNoFurtherReads() {
        let fake = Self.buttons(5)
        fake.inject(.timeout, .role, at: 0)
        let result = walk(fake)
        #expect(result.rows.isEmpty)
        #expect(result.truncated)
        #expect(result.reason == .timeout)
        #expect(result.errors == 1)
        #expect(fake.calls.last == .read(0, .role))
        #expect(!fake.readIndices.contains(1))
    }

    @Test func timeoutMidWalkKeepsEarlierRowsAndDropsTheHalfReadRow() throws {
        let fake = Self.buttons(5)
        fake.inject(.timeout, .selected, at: 3)
        let result = walk(fake)
        #expect(result.rows.map(\.label) == [nil, "b0", "b1"])
        #expect(result.reason == .timeout)
        #expect(fake.calls.last == .read(3, .selected))
        #expect(!fake.readIndices.contains(4))
    }

    @Test func timeoutOnRootWindowsOrSettableStops() {
        let windows = Self.buttons(2)
        windows.windowsFault = .timeout
        let first = walk(windows)
        #expect(first.reason == .timeout)
        #expect(first.errors == 1)
        let settable = FakeAXBackend()
        let window = settable.add(element("AXWindow"))
        let field = settable.add(element("AXTextField", title: "T"), under: window)
        settable.add(element("AXButton", title: "After"), under: window)
        settable.update(field) { $0.settableFault = .timeout }
        let second = walk(settable)
        #expect(second.reason == .timeout)
        #expect(second.rows.map(\.label) == [nil])
    }

    @Test func plainFailuresDoNotStopTheWalk() {
        let fake = Self.buttons(3)
        fake.inject(.throw, .title, at: 2)
        let result = walk(fake)
        #expect(result.rows.count == 4)
        #expect(!result.truncated)
        #expect(result.reason == nil)
        #expect(result.errors == 1)
    }

    /// Rev 2 item 1: every element gets the 0.15 s timeout before its first read, the app element first.
    @Test(arguments: ["notes_like", "web_like"])
    func everyElementHasItsTimeoutSetBeforeItsFirstRead(_ tree: String) throws {
        let fake = try loadTree(tree)
        _ = walk(fake)
        #expect(fake.calls.first == .setTimeout(FakeAXBackend.appIndex, 0.15))
        let reads = fake.readIndices
        #expect(reads.count > 10)
        for index in reads {
            let first = try #require(fake.calls.first { $0.index == index })
            #expect(first == .setTimeout(index, 0.15), "\(index): \(first)")
        }
        // Security review: the timeout is per reference, so it is never deduplicated by equality; what
        // matters is that every reference read was timed first.
        #expect(fake.untimedReads.isEmpty, "\(fake.untimedReads)")
    }

    @Test func aNodeWhoseTimeoutCannotBeSetIsNeverRead() {
        let fake = Self.buttons(3)
        fake.setTimeoutFaults[2] = .throw
        let result = walk(fake)
        #expect(!fake.readIndices.contains(2))
        #expect(result.rows.map(\.label) == [nil, "b0", "b2"])
        #expect(result.errors == 1)
        let app = Self.buttons(1)
        app.setTimeoutFaults[FakeAXBackend.appIndex] = .throw
        #expect(walk(app).rows.isEmpty)
        #expect(app.calls == [.setTimeout(FakeAXBackend.appIndex, 0.15)])
    }

    @Test func realClockIsMonotonicAndReportsWalkTime() throws {
        let result = Walker.walk(pid: 4242, backend: Self.buttons(3))
        #expect(result.rows.count == 4)
        #expect(result.walkMicros >= 0)
        let walker = try AccessPaths.read(AccessPaths.sources.appendingPathComponent("Walker.swift"))
        #expect(walker.contains("ContinuousClock()"))
    }

    @Test func realBackendUsesTheBoundedAPIs() throws {
        let name = "Real" + "AXBackend.swift"
        let text = try AccessPaths.read(AccessPaths.sources.appendingPathComponent(name))
            .split(separator: "\n").map { line in
                line.range(of: "//").map { String(line[..<$0.lowerBound]) } ?? String(line)
            }
            .joined(separator: "\n")
        for api in [
            "AXUIElementSetMessagingTimeout(", "AXUIElementCopyAttributeValues(",
            "AXUIElementGetAttributeValueCount(", "CFStringGetLength(", "CFStringCreateWithSubstring(",
            "kAXVisibleRowsAttribute", "kAXVisibleChildrenAttribute", "kAXHeaderAttribute",
        ] {
            #expect(text.contains(api), "\(api)")
        }
        #expect(!text.contains("AXUIElementCreateSystemWide"))
        #expect(!text.contains("AXUIElementPerformAction"))
        #expect(!text.contains("AXUIElementSetAttributeValue"))
    }
}
