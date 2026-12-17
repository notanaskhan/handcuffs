import Dispatch
import Foundation
import HCClient
import HCInput
import HCInputTestSupport
import HCProtocol
import HCStop
import HCStopTestSupport
import Testing

/// F035 test support: a `StopTapMonitor` over `FakeTap`, wired like `ClientApp` to a real `SessionGuard`
/// whose `tell` is the real acknowledger. No real tap, no TCC, no posted input, no real exit.
final class TapRig: @unchecked Sendable {
    let tap = FakeTap()
    let clock = ManualClock()
    let timer = ManualTimer()
    let book = Ledgerbook()
    let latch = StopLatch()
    let ledger: HeldLedger
    let guardian: SessionGuard
    let monitor: StopTapMonitor
    let afterRelease = DispatchSemaphore(value: 0)
    private let lock = NSLock()
    private var live = false
    private var secure = false
    private var sentMessages: [HCMessage] = []
    private var endLiveCalls = 0
    private(set) var pauses: [TimeInterval] = []
    /// Runs inside each creation retry pause (tests flip the fake there).
    var onPause: (Int) -> Void = { _ in }

    init(backend: Bool = true) {
        let (book, latch) = (book, latch)
        let sink = FakeEventSink(onPost: { event in
            book.add(describeUp(event))
        })
        ledger = StopRelease.ledger(sink: sink, latch: latch, processStart: FakeProcessStarts.alwaysRunning)
        let box = WeakBox()
        weakSelf = box
        guardian = SessionGuard(
            latch: latch, ledger: ledger, log: { book.add("log \($0)") },
            tell: StopRelease.acknowledger(
                send: { message in
                    box.rig?.record(message)
                    if case .stop(let body) = message.body { book.add("send \(body.source.rawValue)") }
                    return true
                }, log: { book.add("log \($0)") }, clock: { 9 }),
            exit: { code in book.add("exit \(code)") }, pause: { _ in })
        let after = afterRelease
        guardian.attach(afterRelease: { reason in
            book.add("after \(reason.rawValue)")
            after.signal()
        })
        guardian.attach(close: { book.add("close") })
        let sessionGuard = guardian
        let ledger = ledger
        monitor = StopTapMonitor(
            backend: backend ? tap : nil, latch: latch,
            onStop: StopRelease.handler(
                ledger: ledger, log: { book.add("log \($0)") },
                acknowledge: { sessionGuard.latched($0) }),
            endLive: {
                box.rig?.countEndLive()
                sessionGuard.stop(.tapLost)
            },
            isLive: { box.rig?.isLive ?? false }, secureInput: { box.rig?.isSecure ?? false },
            clock: clock.source, timer: timer,
            pause: { seconds in box.rig?.recordPause(seconds) })
        box.rig = self
    }

    private let weakSelf: WeakBox

    final class WeakBox: @unchecked Sendable {
        weak var rig: TapRig?
    }

    var isLive: Bool {
        get { lock.withLock { live } }
        set { lock.withLock { live = newValue } }
    }

    var isSecure: Bool {
        get { lock.withLock { secure } }
        set { lock.withLock { secure = newValue } }
    }

    func record(_ message: HCMessage) { lock.withLock { sentMessages.append(message) } }
    var sent: [HCMessage] { lock.withLock { sentMessages } }

    /// The sources of every wire `stop` sent.
    var stopSources: [StopSource] {
        sent.compactMap { message in
            if case .stop(let body) = message.body { return body.source }
            return nil
        }
    }

    func countEndLive() { lock.withLock { endLiveCalls += 1 } }
    var endLiveCount: Int { lock.withLock { endLiveCalls } }

    func recordPause(_ seconds: TimeInterval) {
        let index = lock.withLock {
            pauses.append(seconds)
            return pauses.count
        }
        onPause(index)
    }

    /// `.enable` calls the fake saw.
    var enables: Int { tap.calls.filter { if case .enable = $0 { true } else { false } }.count }

    /// cmd↓ on pid 4242 through the ledger.
    func holdCmd() {
        #expect(ledger.down(.modifier(.command), pid: 4242, agent: testAgent) == .posted)
    }

    /// Esc twice, 0.5 s apart, through the fake tap.
    func doubleEsc() {
        tap.key()
        clock.advance(0.5)
        tap.key()
    }

    /// Waits for the guard's after-release step, then for the guard queue to drain.
    func waitForRelease() -> Bool {
        let got = afterRelease.wait(timeout: .now() + 3) == .success
        guardian.queue.sync {}
        return got
    }

    /// Lets the controller's async `onTapLost` (and any poll it makes) and the guard queue settle.
    func settle() {
        Thread.sleep(forTimeInterval: 0.1)
        guardian.queue.sync {}
    }

    /// Book entries from the first `log` / `send` / `after` / `up` on.
    var afterDowns: [String] { Array(book.values.drop(while: { $0.hasPrefix("down") })) }
}
