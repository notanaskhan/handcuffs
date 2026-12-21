import Foundation
import HCClient
import HCProtocol
import HCStop
import Synchronization
import Testing

/// F049: the replay window (§ 2.3), the arm tag (Rev 2 V12), the sleep gap (Rev 2 V4), the launch location
/// rule (Rev 2 V8) and the act path's reply and sleep handling.
struct ActPartsTests {
    @Test func replayWindowRefusesARepeatAndEvictsOnlyExpired() {
        let window = ReplayWindow(capacity: 2)
        #expect(window.record("act_a", expiresNs: 100, now: 50) == .fresh)
        #expect(window.record("act_a", expiresNs: 100, now: 50) == .replayed)
        #expect(window.record("act_b", expiresNs: 200, now: 50) == .fresh)
        #expect(window.record("act_c", expiresNs: 300, now: 60) == .full)  // nothing expired: fail closed
        #expect(window.record("act_c", expiresNs: 300, now: 150) == .fresh)  // act_a expired, evicted
        #expect(window.record("act_b", expiresNs: 200, now: 150) == .replayed)  // a live id is never evicted
    }

    @Test func armTagIsSetOnceAndComparedByBytes() {
        let tag = ArmTag()
        #expect(tag.value == nil && !tag.matches("msg_armarmarm0001"))
        #expect(tag.setOnce("msg_armarmarm0001"))
        #expect(!tag.setOnce("msg_another00000001"))
        #expect(tag.value == "msg_armarmarm0001" && tag.matches("msg_armarmarm0001"))
        #expect(!tag.matches("msg_another00000001"))
    }

    @Test func sleepGapEndsLiveOnlyPastTheThreshold() {
        let up = Mutex<Int64>(1_000)
        let cont = Mutex<Int64>(5_000)
        let gap = SleepGap(uptime: { up.withLock { $0 } }, continuous: { cont.withLock { $0 } })
        #expect(!gap.slept())  // before mark
        gap.mark()
        cont.withLock { $0 += 400_000_000 }
        #expect(!gap.slept())
        cont.withLock { $0 += 200_000_000 }
        #expect(gap.slept())
    }

    @Test func launchLocationRule() {
        let home = "/Users/me"
        #expect(LaunchTrust.allowedLocation("/Applications/Google Chrome.app", home: home))
        #expect(LaunchTrust.allowedLocation("/System/Applications/Notes.app", home: home))
        #expect(LaunchTrust.allowedLocation("/System/Library/CoreServices/Finder.app", home: home))
        #expect(!LaunchTrust.allowedLocation("/Users/me/Downloads/Google Chrome.app", home: home))
        // F191 (L35, intentional change): the current user's ~/Applications is a root; another user's is not.
        #expect(LaunchTrust.allowedLocation("/Users/me/Applications/Notes.app", home: home))
        #expect(!LaunchTrust.allowedLocation("/Users/other/Applications/Notes.app", home: home))
        #expect(!LaunchTrust.allowedLocation("/Applications/../tmp/Evil.app", home: home))
    }

    @Test func aSleptMacEndsLiveAndRefusesTheAct() throws {
        let rig = ActRig()
        let up = Mutex<Int64>(0)
        let cont = Mutex<Int64>(0)
        let gap = SleepGap(uptime: { up.withLock { $0 } }, continuous: { cont.withLock { $0 } })
        gap.mark()
        cont.withLock { $0 += 600_000_000 }
        let slept = Mutex(0)
        let path = ActPath(
            queue: DispatchQueue(label: "test.act"), checks: rig.checks, executor: rig.executor,
            sleepGap: gap,
            armTag: rig.armTag, onSleep: { slept.withLock { $0 += 1 } })
        let message = try rig.act()
        let outcome = path.answer(message, rig.body(message))
        #expect(outcome.status == .refused && outcome.reason == .stopped)
        #expect(slept.withLock { $0 } == 1 && rig.sink.attempts == 0)
    }

    @Test func replyCarriesTheActsAgentAndIdAndNoTimingsWhenRefused() throws {
        let rig = ActRig()
        let message = try rig.act()
        let refused = ActPath.reply(
            message, rig.body(message), ActExecutor.Outcome(status: .refused, reason: .replayed, actUs: 9),
            tsNs: 1)
        guard case .actResult(let body) = refused.body else {
            Issue.record("not an act_result")
            return
        }
        #expect(refused.agent == message.agent && body.actionId == rig.body(message).actionId)
        #expect(body.reason == .replayed && body.actUs == nil && body.readback == nil)
        _ = try refused.encodeCanonical()  // schema-valid
    }
}
