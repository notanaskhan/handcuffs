import Dispatch
import Foundation
import HCAccess
import HCAccessTestSupport
import HCClient
import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

/// F029: the bridge entry point. `handle` hops to the observe queue (never the caller's, never the main
/// thread), echoes the agent, sends one schema-valid observation, and maps "not trusted" to exit 3.
extension HCClientTests {
    @Test func handleRunsReachOnTheObserveQueueAndSendsOneObservation() throws {
        let scene = Scene()
        let outbox = Outbox()
        let service = scene.service(outbox)
        service.handle(try observeMessage(agent: "agt_cli"))
        #expect(outbox.done.wait(timeout: .now() + 10) == .success)
        service.queue.sync {}
        #expect(!scene.log.queueLabels.isEmpty)
        #expect(scene.log.queueLabels.allSatisfy { $0 == ObserveService.queueLabel })
        #expect(!scene.log.onMainThread.contains(true))
        let message = try #require(outbox.messages.first)
        #expect(outbox.messages.count == 1 && outbox.exits.isEmpty)
        #expect(message.agent == "agt_cli" && message.type == .observation)
        let encoded = try message.encodeCanonical()
        #expect(try HCMessage.decode(line: encoded) == message)
    }

    @Test func notTrustedExits3AndSendsNothing() throws {
        let scene = Scene(counter: FakeAXCounter(error: .apiDisabled))
        let outbox = Outbox()
        let service = scene.service(outbox)
        service.handle(try observeMessage())
        #expect(outbox.done.wait(timeout: .now() + 10) == .success)
        service.queue.sync {}
        #expect(outbox.exits == [ClientExit.exitAccessibilityNotTrusted])
        #expect(ClientExit.exitAccessibilityNotTrusted == 3)
        #expect(outbox.messages.isEmpty)
        #expect(scene.backend.calls.isEmpty)
        #expect(observeNow(service, try observeBody()) == nil)
    }

    @Test func otherAXFailuresAreNotTreatedAsNotTrusted() throws {
        let scene = Scene(counter: FakeAXCounter(error: .failed(-25_200)))
        let body = try #require(observeNow(scene.service(Outbox()), try observeBody()))
        #expect(body.reach == .offSpace)
    }

    @Test func messagesOtherThanObserveAreIgnored() throws {
        let scene = Scene()
        let outbox = Outbox()
        let service = scene.service(outbox)
        let stopped = try HCMessage.decode(
            line: Data(
                "{\"agent\":\"agt_session\",\"body\":{\"cancelled\":0},\"id\":\"msg_0008stopped\",\"ts_ns\":1,\"type\":\"stopped\",\"v\":1}"
                    .utf8))
        service.handle(stopped)
        service.queue.sync {}
        #expect(outbox.messages.isEmpty && outbox.exits.isEmpty && scene.log.entries.isEmpty)
    }

    @Test func clientSourcesNeverPrintAndNeverTouchStdout() throws {
        let files = try FileManager.default.contentsOfDirectory(atPath: ClientPaths.sources.path)
            .filter { $0.hasSuffix(".swift") }
        #expect(!files.isEmpty)
        for name in files {
            let code = try ClientPaths.read(ClientPaths.sources.appendingPathComponent(name))
            // A real print( call, not a name that ends in it (fingerprint(...), vision-core).
            #expect(!code.contains(try Regex(#"(^|[^A-Za-z0-9_])print\("#)), "\(name)")
            #expect(!code.contains("stdout"), "\(name)")
            #expect(!code.contains("HCAccessTestSupport") && !code.contains("HCReachTestSupport"), "\(name)")
        }
    }
}
