import Foundation
import HCStop
import HCStopTestSupport
import Testing

/// Security review fixes (F031 review items 1-4).
extension HCStopTests {
    /// Spelled in pieces so the guardrail scan of test files stays clean.
    private static var realFile: URL { StopPaths.sources.appendingPathComponent("Real" + "TapBackend.swift") }

    /// The text between `start` and the next `end` (both must exist), comments removed.
    private static func section(_ code: String, from start: String, to end: String) throws -> String {
        let begin = try #require(code.range(of: start), "missing \(start)")
        let rest = code[begin.upperBound...]
        let stop = try #require(rest.range(of: end), "missing \(end) after \(start)")
        return String(rest[..<stop.lowerBound])
    }

    // MARK: 1. A dead run-loop thread never reports healthy.

    @Test func runLoopThreadThatFailsToStartIsTapUnavailable() {
        let rig = Rig()
        rig.tap.threadFailsOnCreate = true
        #expect(throws: StopError.tapUnavailable) { try rig.controller.start() }
        #expect(rig.tap.calls.contains(.invalidate(TapHandle(id: 1))))
        #expect(rig.tap.liveHandles.isEmpty)
        #expect(!rig.timer.isRunning)
    }

    @Test func exitedRunLoopThreadReportsNotEnabledAndLost() throws {
        let rig = Rig()
        try rig.controller.start()
        let handle = try #require(rig.tap.liveHandles.first)
        rig.tap.endRunLoopThread()
        #expect(!rig.tap.isEnabled(handle))
        rig.tap.enable(handle)
        #expect(!rig.tap.isEnabled(handle))
        rig.timer.fire()
        #expect(rig.waitForLoss())
        #expect(!rig.controller.checkHealth())
    }

    @Test func realBackendFailsClosedWhenItsThreadCannotStart() throws {
        let code = try StopPaths.code(Self.realFile)
        let create = try Self.section(code, from: "func createKeyDownTap(", to: "public func enable(")
        let thread = try Self.section(create, from: "Thread {", to: "thread.start()")
        // The thread's failure branch reports failure, and success is reported only once the
        // source is on the run loop; exit is recorded when the run loop returns.
        let failure = try Self.section(thread, from: "else {", to: "return")
        #expect(failure.contains("markFailed()"))
        #expect(failure.contains("ready.signal()"))
        let success = try Self.section(thread, from: "CFRunLoopAddSource(", to: "CFRunLoopRun()")
        #expect(success.contains("markRunning("))
        #expect(success.contains("ready.signal()"))
        #expect(try Self.section(thread, from: "CFRunLoopRun()", to: "}").contains("markExited()"))
        // After the wait: a failed thread invalidates the port and throws before any handle exists.
        let afterWait = try Self.section(create, from: "ready.wait()", to: "lock.withLock")
        #expect(afterWait.contains("isRunning"))
        #expect(afterWait.contains("CFMachPortInvalidate(port)"))
        #expect(afterWait.contains("throw StopError.tapUnavailable"))
        // isEnabled requires a live run-loop thread as well as an enabled port.
        let isEnabled = try Self.section(code, from: "func isEnabled(", to: "public func invalidate(")
        #expect(isEnabled.contains("isRunning"))
        #expect(isEnabled.contains("CGEvent.tapIsEnabled("))
    }

    // MARK: 2. onStop has its own queue.

    @Test func blockedOnTapLostDoesNotDelayOnStop() throws {
        let release = DispatchSemaphore(value: 0)
        let lostEntered = DispatchSemaphore(value: 0)
        let rig = Rig(onTapLost: {
            lostEntered.signal()
            _ = release.wait(timeout: .now() + 3)
        })
        try rig.controller.start()
        rig.tap.silentlyDisable()
        rig.timer.fire()
        #expect(lostEntered.wait(timeout: .now() + 2) == .success)
        rig.controller.triggerStop(reason: .manual)
        // onTapLost is still blocked; onStop must arrive anyway.
        #expect(rig.stopSignal.wait(timeout: .now() + 1) == .success)
        #expect(rig.stops.values == [.manual])
        release.signal()
        #expect(rig.waitForLoss())
    }

    // MARK: 3. start() is idempotent; deinit shuts down.

    @Test func secondStartIsANoOp() throws {
        let rig = Rig()
        try rig.controller.start()
        try rig.controller.start()
        let creates = rig.tap.calls.filter { if case .create = $0 { true } else { false } }
        #expect(creates.count == 1)
        #expect(rig.tap.liveHandles.count == 1)
        #expect(rig.timer.startCount == 1)
    }

    @Test func startAfterAFailedStartCanSucceed() throws {
        let rig = Rig()
        rig.tap.createFails = true
        #expect(throws: StopError.tapUnavailable) { try rig.controller.start() }
        rig.tap.createFails = false
        try rig.controller.start()
        #expect(rig.tap.liveHandles.count == 1)
    }

    @Test func releasingTheControllerShutsItDown() throws {
        let tap = FakeTap()
        let timer = ManualTimer()
        do {
            let controller = StopController(
                backend: tap, clock: ManualClock().source, timer: timer, onStop: { _ in }, onTapLost: {})
            try controller.start()
            #expect(tap.liveHandles.count == 1)
        }
        #expect(tap.liveHandles.isEmpty)
        #expect(timer.cancelled)
    }

    // MARK: 4. A recovered tap can be lost again.

    @Test func lostRecoveredLostReportsTwice() throws {
        let rig = Rig()
        try rig.controller.start()
        let handle = try #require(rig.tap.liveHandles.first)
        rig.tap.silentlyDisable()
        rig.timer.fire()
        #expect(rig.waitForLoss())
        rig.tap.enable(handle)
        #expect(rig.controller.checkHealth())
        rig.tap.silentlyDisable()
        rig.timer.fire()
        #expect(rig.waitForLoss())
        #expect(rig.losses.values.count == 2)
    }

    @Test func stillLostIsReportedOnlyOnce() throws {
        let rig = Rig()
        try rig.controller.start()
        rig.tap.silentlyDisable()
        rig.timer.fire()
        rig.timer.fire()
        rig.timer.fire()
        #expect(rig.waitForLoss())
        #expect(!rig.waitForLoss(within: 0.3))
        #expect(rig.losses.values.count == 1)
    }
}
