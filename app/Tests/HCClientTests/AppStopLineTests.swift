import Darwin
import Dispatch
import Foundation
import HCClient
import HCProtocol
import HCStop
import Testing

/// F101 (docs/sprints/F101.md § 2, ADR 0032): the menu-bar app's stop line takes the gesture's own path with
/// source `button` (test step 2's client half; the app half is `StopPathTests`). Real pipes, `TapRig`'s fake
/// tap, fake sink and recording send; nothing is posted, no real exit.
@Suite(.serialized) struct AppStopLineTests {
    /// A pipe whose read end is watched as the stop line of `rig`.
    final class Line: @unchecked Sendable {
        let read: Int32
        let write: Int32
        let gone = DispatchSemaphore(value: 0)
        private let lock = NSLock()
        private var order: [String] = []

        init() {
            var fds: [Int32] = [0, 0]
            precondition(pipe(&fds) == 0)
            (read, write) = (fds[0], fds[1])
        }

        func watch(_ rig: TapRig) {
            let line = AppStopLine.open(read)
            line.watch(
                queue: DispatchQueue(label: "test.app-line"),
                onStop: { [self] in
                    lock.withLock { order.append("stop") }
                    rig.monitor.manualStop()
                },
                onGone: { [self] in
                    lock.withLock { order.append("gone") }
                    gone.signal()
                })
        }

        func byte() { _ = withUnsafeBytes(of: UInt8(0x73)) { Darwin.write(write, $0.baseAddress, 1) } }
        func closeWrite() { close(write) }
        var calls: [String] { lock.withLock { order } }
    }

    /// The trace of a stop with `source` names made neutral, so two paths can be compared.
    static func neutral(_ values: [String]) -> [String] {
        values.map {
            $0.replacingOccurrences(of: "double_esc", with: "<reason>")
                .replacingOccurrences(of: "manual", with: "<reason>")
                .replacingOccurrences(of: "gesture", with: "<source>")
                .replacingOccurrences(of: "button", with: "<source>")
        }
    }

    func gestureTrace(backend: Bool = true) -> [String] {
        let rig = TapRig(backend: backend)
        rig.monitor.start()
        rig.holdCmd()
        rig.doubleEsc()
        #expect(rig.waitForRelease())
        return rig.afterDowns
    }

    @Test func aByteTakesTheGesturesPathWithSourceButton() {
        let rig = TapRig()
        rig.monitor.start()
        rig.holdCmd()
        let line = Line()
        line.watch(rig)
        line.byte()
        #expect(rig.waitForRelease())
        #expect(rig.latch.reason == .manual)
        #expect(
            rig.afterDowns == ["up command 4242", "log hc-client: stopped", "send button", "after manual"])
        #expect(rig.stopSources == [.button])
        #expect(Self.neutral(rig.afterDowns) == Self.neutral(gestureTrace()))
        line.closeWrite()
    }

    @Test func withoutATapTheFallbackGivesTheSameTrace() {
        let rig = TapRig(backend: false)
        rig.monitor.start()
        rig.holdCmd()
        let line = Line()
        line.watch(rig)
        line.byte()
        #expect(rig.waitForRelease())
        #expect(rig.latch.reason == .manual)
        #expect(
            rig.afterDowns == ["up command 4242", "log hc-client: stopped", "send button", "after manual"])
        line.closeWrite()
    }

    @Test func aByteWrittenBeforeTheWatchStartsStopsAtOnce() {
        let rig = TapRig()
        rig.monitor.start()
        let line = Line()
        line.byte()
        line.watch(rig)
        #expect(rig.waitForRelease())
        #expect(rig.stopSources == [.button])
        line.closeWrite()
    }

    @Test func manyBytesStopOnce() {
        let rig = TapRig()
        rig.monitor.start()
        let line = Line()
        line.watch(rig)
        for _ in 0..<5 { line.byte() }
        #expect(rig.waitForRelease())
        rig.settle()
        #expect(rig.stopSources == [.button])
        #expect(line.calls == ["stop"])
        line.closeWrite()
    }

    @Test func eofStopsThenSaysTheAppIsGone() {
        let rig = TapRig()
        rig.monitor.start()
        rig.holdCmd()
        let line = Line()
        line.watch(rig)
        line.closeWrite()
        #expect(line.gone.wait(timeout: .now() + 3) == .success)
        #expect(rig.waitForRelease())
        #expect(line.calls == ["stop", "gone"])
        #expect(rig.stopSources == [.button])
    }

    // --- take(environment:) -------------------------------------------------------------------------------

    @Test func absentIsNothing() {
        var unset: [String] = []
        #expect(AppStopLine.take(environment: [:], unset: { unset.append($0) }) == .absent)
        #expect(unset.isEmpty)
    }

    @Test(arguments: ["", "abc", "-4", "2", "0", "4x", " 5", "1234567", "+5"])
    func badValuesAreUnusableAndUnset(_ value: String) {
        var unset: [String] = []
        let taken = AppStopLine.take(environment: [AppStopLine.variable: value], unset: { unset.append($0) })
        #expect(taken == .unusable)
        #expect(unset == [AppStopLine.variable])
    }

    @Test func onlyAReadOnlyFifoIsUsableAndItGetsCloexec() throws {
        let line = Line()
        defer {
            close(line.read)
            close(line.write)
        }
        let env = { (fd: Int32) in [AppStopLine.variable: String(fd)] }
        #expect(AppStopLine.take(environment: env(line.write), unset: { _ in }) == .unusable)  // write end
        #expect(AppStopLine.take(environment: env(999), unset: { _ in }) == .unusable)  // not open
        let file = open("/dev/null", O_RDONLY)
        defer { close(file) }
        #expect(AppStopLine.take(environment: env(file), unset: { _ in }) == .unusable)  // not a FIFO
        let dir = NSTemporaryDirectory() + "hc-f101-fifo-\(getpid())"
        unlink(dir)
        #expect(mkfifo(dir, 0o600) == 0)
        defer { unlink(dir) }
        let both = open(dir, O_RDWR | O_NONBLOCK)
        defer { close(both) }
        #expect(AppStopLine.take(environment: env(both), unset: { _ in }) == .unusable)  // O_RDWR (M40)
        #expect(fcntl(line.read, F_GETFD) & FD_CLOEXEC == 0)
        #expect(AppStopLine.take(environment: env(line.read), unset: { _ in }) == .line(line.read))
        #expect(fcntl(line.read, F_GETFD) & FD_CLOEXEC != 0)
    }
}
