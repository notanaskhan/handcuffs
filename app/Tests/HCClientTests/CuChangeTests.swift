import Foundation
import HCProtocol
import Testing

@testable import HCClient

/// ADR 0082: the input result says whether the front window changed after a pointer or key step.
struct CuChangeTests {
    static let calm = CuSnapshot(front: CuRig.pid, title: "Inbox", focus: 1, count: 120, digest: 7)

    @Test func theFirstDifferenceIsAChange() {
        var reads = [
            Self.calm, Self.calm,
            CuSnapshot(front: CuRig.pid, title: "Inbox", focus: 2, count: 120, digest: 7),
        ]
        var slept = 0
        let got = CuChange.watch(
            before: Self.calm, read: { reads.isEmpty ? Self.calm : reads.removeFirst() },
            sleepMs: { slept += $0 },
            stopped: { false })
        #expect(got == true && slept == 3 * CuChange.stepMs)
    }

    /// 2026-12-26 (editing): a click or key that only moves the caret in the focused field is a change.
    @Test func aCaretMoveAloneIsAChange() {
        var before = Self.calm
        before.caret = "3,0/40"
        var after = before
        after.caret = "40,0/40"
        #expect(
            CuChange.watch(before: before, read: { after }, sleepMs: { _ in }, stopped: { false }) == true)
        #expect(
            CuChange.watch(before: before, read: { before }, sleepMs: { _ in }, stopped: { false }) == false)
    }

    @Test func nothingChangedWithinTheCapIsFalseAndUnreadableIsNil() {
        var slept = 0
        #expect(
            CuChange.watch(
                before: Self.calm, read: { Self.calm }, sleepMs: { slept += $0 }, stopped: { false }) == false
        )
        #expect(slept >= CuChange.capMs && slept < CuChange.capMs + CuChange.stepMs)
        #expect(
            CuChange.watch(before: Self.calm, read: { nil }, sleepMs: { _ in }, stopped: { false }) == nil)
        #expect(
            CuChange.watch(before: nil, read: { Self.calm }, sleepMs: { _ in }, stopped: { false }) == nil)
        #expect(
            CuChange.watch(before: Self.calm, read: { Self.calm }, sleepMs: { _ in }, stopped: { true })
                == nil)
    }

    /// Three different apps: a click that changed the window, a key that changed nothing, typing (not measured).
    @Test(arguments: ["com.google.Chrome", "com.apple.mail", "com.tinyspeck.slackmacgap"])
    func theInputResultCarriesIt(_ bundle: String) throws {
        let rig = CuRig()
        rig.front = CuApp(pid: CuRig.pid, bundleID: bundle, name: nil)
        rig.under = rig.front
        var after = Self.calm
        after.title = "Sent"
        let service = rig.service(snapshots: [Self.calm, Self.calm, after])
        let click = deliverInput(
            service, try rig.message("left_click", args: ["point": ["x": 5, "y": 5]], bundle: bundle))
        #expect(click.status == .done && click.changed == true)
        let quiet = rig.service(snapshots: [Self.calm])
        let key = deliverInput(quiet, try rig.message("key", args: ["text": "cmd+l"], bundle: bundle))
        #expect(key.status == .done && key.changed == false)
        let typed = deliverInput(
            rig.service(snapshots: [Self.calm, after]),
            try rig.message("type", args: ["text": "hi"], bundle: bundle))
        #expect(typed.changed == nil)
        let refused = deliverInput(
            rig.service(snapshots: [Self.calm, after]),
            try rig.message("left_click", args: ["point": ["x": 2000, "y": 5]], bundle: bundle))
        #expect(refused.status == .refused && refused.changed == nil)
    }
}

func deliverInput(_ service: CuService, _ message: HCMessage) -> InputResultBody {
    guard case .input(let body) = message.body else { fatalError("not an input") }
    return service.run(message, body)
}

extension CuRig {
    /// A service whose snapshots answer in order (the last one repeats).
    func service(snapshots: [CuSnapshot]) -> CuService {
        var made = world
        let queue = SnapshotQueue(snapshots)
        made.snapshot = { _ in queue.next() }
        let checks = CuChecks(
            latch: latch, arming: arming, armTag: armTag, replay: ReplayWindow(), fence: nil, shots: shots,
            world: made)
        return CuService(
            checks: checks, input: CuInput(checks: checks, ledger: ledger), capture: NoCapture(),
            send: { _ in })
    }
}

final class SnapshotQueue: @unchecked Sendable {
    private let lock = NSLock()
    private var items: [CuSnapshot]

    init(_ items: [CuSnapshot]) { self.items = items }

    func next() -> CuSnapshot? {
        lock.withLock { items.count > 1 ? items.removeFirst() : items.first }
    }
}
