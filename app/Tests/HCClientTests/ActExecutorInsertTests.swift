import Foundation
import HCAccess
import HCClient
import HCProtocol
import Testing

/// F049 security review LOWs on the insert path, moved out of ActExecutorTests (file size) by F058.
extension ActExecutorTests {
    @Test func insertRefusesANonTextRoleEvenWhenSettable() throws {
        let rig = ActRig()
        rig.fake.focus = .element(node(1), owner: ActRig.pid)  // an AXButton with a settable selection
        rig.fake.settable = [1]
        rig.fake.ranges[1] = (0, 0)
        rig.fake.values[1] = "Send"
        let outcome = rig.answer(
            try rig.act(Self.insert, target: "fp_000000000000000a", focusFp: "fp_000000000000000a"))
        #expect(outcome.status == .failed && outcome.reason == .unsupported)  // mutant M26
        #expect(rig.fake.writes.isEmpty && rig.sink.attempts == 0)
    }

    @Test func aTimedOutWriteIsUnverifiableNotAxError() throws {
        // F058 R4 (intentional change): an erroring write is read back first; these read back unchanged.
        let rig = ActRig()
        rig.fake.writeResult = .timedOut
        rig.fake.lyingSet = true
        let outcome = rig.answer(try rig.act(Self.insert, target: Self.target))
        #expect(outcome.status == .unverifiable && outcome.reason == nil)  // it may have happened
        let failed = ActRig()
        failed.fake.writeResult = .failed
        failed.fake.lyingSet = true
        // F184 (keystroke-typing): typed instead; the fake world ignores keys, so "may have acted".
        #expect(failed.answer(try failed.act(Self.insert, target: Self.target)).status == .unverifiable)
    }
}
