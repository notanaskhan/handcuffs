import Foundation
import Testing

/// F185 guardrails (contract § 5.3, Rev 2.1 R2.1-2/R2.1-3), each with a planted meta test.
/// - G-R1: the cancel path can only release. `TaskCancelHandler.swift` never posts (`down(`, `post(`, `CGEvent`),
///   never waits on a queue synchronously (`.sync`: the act queue is serial, a sync onto it from its own work item
///   deadlocks), and it is the only HCClient file that calls `release(agent:`.
/// - G-R7: the bring-forward path never syncs onto the observe service's queue, and the cancel path never aborts
///   the bring-forward engine (`abort(` would refuse every later bring of this process).
@Suite struct TaskCancelGuardrailTests {
    static let handler = "HCClient/TaskCancelHandler.swift"
    static let bringFiles = [
        "HCClient/BringForwardService.swift", "HCClient/BringForwardWiring.swift", handler,
    ]
    static let fixIt = """
        A task cancel only raises the fence, releases the agent's held input (HeldLedger.release(agent:)), ends \
        its hold (BringForwardService.cancel) and acks. Post nothing, never .sync onto a queue, never abort() the \
        engine; a bring step in flight ends through its own fence check (docs/sprints/F185.md Rev 2.1).
        """

    static func tree() throws -> [(path: String, code: String)] { try LifecycleGuardrailTests.tree() }

    /// G-R1 on one file's code (comments stripped): the banned calls it contains.
    static func releaseOnlyViolations(_ code: String) -> [String] {
        let word = "(?:^|[^A-Za-z0-9_])"  // `\b` treats `ledger.down` as one Unicode word
        let banned = [
            word + #"down\s*\("#, word + #"post\s*\("#, "CGEvent", #"\.sync\s*[\({]"#, word + #"abort\s*\("#,
        ]
        return banned.filter { code.contains(try! Regex($0)) }
    }

    /// G-R7 on one file's code: a synchronous wait on the observe service's queue.
    static func syncsOntoServiceQueue(_ code: String) -> Bool {
        code.contains(try! Regex(#"service\s*\.\s*queue\s*\.\s*sync"#))
            || code.contains(try! Regex(#"actQueue\s*\.\s*sync"#))
    }

    @Test func theCancelHandlerOnlyReleases() throws {
        let code = try #require(try Self.tree().first { $0.path == Self.handler }?.code)
        #expect(Self.releaseOnlyViolations(code).isEmpty, "\(Self.fixIt)")
        #expect(code.contains("ledger.release(agent:"))
    }

    @Test func onlyTheCancelHandlerReleasesOneAgent() throws {
        let hits = LifecycleGuardrailTests.hits(#"\.release\s*\(\s*agent\s*:"#, in: try Self.tree())
        #expect(hits == [Self.handler], "\(Self.fixIt)")
    }

    @Test func theBringPathNeverSyncsOntoTheServiceQueue() throws {
        let tree = try Self.tree()
        for path in Self.bringFiles {
            let code = try #require(tree.first { $0.path == path }?.code, "\(path)")
            #expect(!Self.syncsOntoServiceQueue(code), "\(path). \(Self.fixIt)")
        }
    }

    @Test func plantedViolationsAreCaught() {
        #expect(Self.releaseOnlyViolations("ledger.down(.key(1), pid: 1, agent: a)").count == 1)
        #expect(Self.releaseOnlyViolations("try sink.post(event)").count == 1)
        #expect(Self.releaseOnlyViolations("let e = CGEvent(source: nil)").count == 1)
        #expect(Self.releaseOnlyViolations("actQueue.sync { x() }").count == 1)
        #expect(Self.releaseOnlyViolations("queue.sync(execute: work)").count == 1)
        #expect(Self.releaseOnlyViolations("runner.abort()").count == 1)
        #expect(Self.releaseOnlyViolations("self.ledger.release(agent: agent); queue.async { }").isEmpty)
        #expect(Self.syncsOntoServiceQueue("service.queue.sync { service.preAct(app) }"))
        #expect(Self.syncsOntoServiceQueue("parts.service .queue. sync(execute: w)"))
        #expect(!Self.syncsOntoServiceQueue("service.queue.async { }"))
    }
}
