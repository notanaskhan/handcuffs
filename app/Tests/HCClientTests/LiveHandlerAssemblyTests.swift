import Foundation
import HCClient
import HCProtocol
import HCStop
import Testing

/// F049 (evaluator MEDIUM 4): the act path as ClientApp assembles it (LiveHandler + ActPath on its own queue),
/// fakes behind the OS seams and spies at the sink, the AX writer and the launcher.
@Suite(.serialized) struct LiveHandlerAssemblyTests {
    final class Replies: @unchecked Sendable {
        private let lock = NSLock()
        private var stored: [HCMessage] = []
        var all: [HCMessage] { lock.withLock { stored } }

        func add(_ message: HCMessage) -> Bool {
            lock.withLock { stored.append(message) }
            return true
        }
    }

    func assemble(_ rig: ActRig) -> (LiveHandler, ActPath, Replies) {
        let replies = Replies()
        let queue = DispatchQueue(label: "test.act.\(UUID().uuidString)")
        let path = ActPath(
            queue: queue, checks: rig.checks, executor: rig.executor, sleepGap: rig.sleepGap,
            armTag: rig.armTag, onSleep: { rig.slept += 1 })
        let handler = LiveHandler(
            latch: rig.latch, arming: rig.arming, armRefusal: { nil }, trusted: { true },
            send: { replies.add($0) }, disarmed: {}, reachable: { _ in true }, log: { _ in }, acts: path)
        return (handler, path, replies)
    }

    @Test func testUnreachableZeroPosts() throws {
        let rig = ActRig()
        rig.fake.preActOK = false
        let (handler, path, replies) = assemble(rig)
        handler.handle(try rig.act())
        path.queue.sync {}
        guard case .actResult(let body)? = replies.all.first?.body else {
            Issue.record("no act_result")
            return
        }
        #expect(replies.all.count == 1 && body.status == .refused && body.reason == .unreachable)
        #expect(rig.sink.attempts == 0 && rig.fake.writes.isEmpty && rig.fake.opens.isEmpty)
        #expect(rig.fake.calls.contains("preAct"))
    }

    /// Row 0: acts are agent-scoped; one from `agt_session` gets no reply and reads nothing.
    @Test func anActFromTheSessionAgentIsDropped() throws {
        let rig = ActRig()
        let (handler, path, replies) = assemble(rig)
        var message = try rig.act()
        message.agent = HCMessage.sessionAgent
        handler.handle(message)
        path.queue.sync {}
        #expect(replies.all.isEmpty && rig.sink.attempts == 0 && rig.fake.calls.isEmpty)
    }

    /// Rev 2 V4: the sleep gap is read at every heartbeat too, not only at acts.
    @Test func aHeartbeatAfterASleepEndsLive() {
        let rig = ActRig()
        let (_, path, _) = assemble(rig)
        path.heartbeat()
        #expect(rig.slept == 0)
        rig.gapContinuous.withLock { $0 += 600_000_000 }
        path.heartbeat()
        #expect(rig.slept == 1)
    }
}
