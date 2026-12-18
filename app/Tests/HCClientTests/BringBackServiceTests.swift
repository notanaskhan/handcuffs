import Foundation
import HCClient
import HCProtocol
import HCReach
import HCStop
import Testing

/// F053 (protocol v1.5, contract docs/sprints/F053.md Rev 3 §§ 3.2 and 3.5): the client's `bring_back` handler.
/// Ungated (it works while stopped or unarmed); it acts only on the stored hold, and only when the agent and the
/// action id match it; anything else is `none` and leaves the hold alone. One reply, with no bundle id.
@Suite struct BringBackServiceTests {
    private func held() throws -> BringRig {
        let rig = BringRig(runner: .holding())
        #expect(rig.reply(try bringMessage())?.status == .ok)
        #expect(rig.hold.isHolding)
        return rig
    }

    private func back(_ rig: BringRig, _ message: HCMessage) throws -> (HCMessage, BringBackDoneBody) {
        let out = try #require(rig.service.queue.sync { rig.service.reply(to: message) })
        guard case .bringBackDone(let body) = out.body else {
            Issue.record("not a bring_back_done")
            throw BringBackTestError.notDone
        }
        return (out, body)
    }

    @Test func restoredIsReportedWithItsReturnTime() throws {
        let rig = try held()
        let (out, body) = try back(rig, try bringBackMessage())
        #expect(body == .restored(actionID: "act_1", returnUs: 40_000))
        #expect(out.agent == "agt_main")
        #expect(rig.runner.releases.count == 1 && !rig.hold.isHolding)
    }

    @Test func leftAloneReasonsMapOneToOne() throws {
        let pairs: [(ReleaseReason, BringBackReason)] = [
            (.userMoved, .userMoved), (.secureInput, .secureInput), (.homeGone, .homeGone),
            (.unknownFront, .unknownFront),
        ]
        #expect(pairs.count == ReleaseReason.allCases.count)
        for (release, wire) in pairs {
            let rig = try held()
            rig.runner.releaseResult = .leftAlone(release)
            #expect(try back(rig, try bringBackMessage()).1 == .leftAlone(actionID: "act_1", reason: wire))
        }
    }

    @Test func wrongAgentOrActionIdIsNone() throws {
        let rig = try held()
        #expect(try back(rig, try bringBackMessage(agent: "agt_other")).1 == .none(actionID: "act_1"))
        #expect(try back(rig, try bringBackMessage(action: "act_9")).1 == .none(actionID: "act_9"))
        #expect(rig.runner.releases.isEmpty && rig.hold.isHolding)  // the real hold is untouched
        #expect(try back(rig, try bringBackMessage()).1 == .restored(actionID: "act_1", returnUs: 40_000))
    }

    @Test func noHoldIsNone() throws {
        let rig = BringRig()
        #expect(try back(rig, try bringBackMessage()).1 == .none(actionID: "act_1"))
        #expect(rig.runner.releases.isEmpty)
    }

    @Test func aSecondBringBackIsNone() throws {
        let rig = try held()
        _ = try back(rig, try bringBackMessage())
        #expect(try back(rig, try bringBackMessage()).1 == .none(actionID: "act_1"))
        #expect(rig.runner.releases.count == 1)
    }

    @Test func releaseWorksWhileStoppedOrUnarmed() throws {
        let rig = try held()
        _ = rig.latch.trigger(reason: .doubleEsc)
        rig.arming.end()
        #expect(try back(rig, try bringBackMessage()).1 == .restored(actionID: "act_1", returnUs: 40_000))
    }

    @Test func movedAwayReachesTheRestoreStep() throws {
        let rig = try held()
        rig.hold.noteTakeover()
        rig.runner.releaseResult = .leftAlone(.userMoved)
        #expect(try back(rig, try bringBackMessage()).1 == .leftAlone(actionID: "act_1", reason: .userMoved))
        #expect(rig.runner.releases.first?.movedAway == true)
    }

    @Test func theReplyIsValidOnTheWireAndCarriesNoBundleId() throws {
        let rig = try held()
        let (out, _) = try back(rig, try bringBackMessage())
        let line = try out.encodeCanonical()
        #expect(try HCMessage.decode(line: line) == out)
        let text = String(decoding: line, as: UTF8.self)
        #expect(!text.contains("com.apple") && !text.contains("bundle"))
    }

    @Test func handleAnswersBringBackOnTheQueue() throws {
        let rig = try held()
        rig.service.handle(try bringBackMessage())
        #expect(rig.outbox.done.wait(timeout: .now() + 5) == .success)
        rig.service.queue.sync {}
        guard case .bringBackDone(let body)? = rig.outbox.messages.last?.body else {
            Issue.record("no bring_back_done sent")
            return
        }
        #expect(body.status == .restored)
    }

    @Test func theRequestsHoldFieldReachesTheEngine() throws {
        let rig = BringRig()
        _ = rig.reply(try bringMessage(action: "act_1", hold: true))
        _ = rig.reply(try bringMessage(action: "act_2", hold: false))
        #expect(rig.runner.requests.map(\.hold) == [true, false])
    }
}

enum BringBackTestError: Error { case notDone }
