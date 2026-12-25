import Foundation
import HCAccess
import Testing

@testable import HCClient

/// Speed (plan § 6): a press on a map the brain just read reuses it; an older one, or a gone node, rebuilds.
/// The element's own re-read (`same`) and the pre-down hit check run either way.
@Suite struct MapReuseTests {
    @Test func aYoungMapOfTheJudgedVersionIsNotRebuilt() throws {
        let rig = MapRig()
        let built = try #require(rig.store.current(CuRig.pid)?.builtAtMs)
        rig.clock.sleep(MapActor.reuseMs - 50)
        let done = try rig.act("click", "Continue", role: "AXButton", expected: "any")
        #expect(done.status == .done)
        #expect(rig.store.current(CuRig.pid)?.builtAtMs == built)  // locate did not rebuild
    }

    @Test func anOlderMapIsRebuiltBeforeThePress() throws {
        let rig = MapRig()
        let built = try #require(rig.store.current(CuRig.pid)?.builtAtMs)
        rig.clock.sleep(MapActor.reuseMs + 50)
        let done = try rig.act("click", "Continue", role: "AXButton", expected: "any")
        #expect(done.status == .done)
        #expect((rig.store.current(CuRig.pid)?.builtAtMs ?? built) > built)
    }

    @Test func aChangedLabelIsStillRefusedOnAYoungMap() throws {
        let rig = MapRig()
        rig.ax.setLabel(11, "Delete account")
        let done = try rig.act("click", "Continue", role: "AXButton", expected: "any")
        #expect(done.status == .refused && done.reason == .stale)
    }
}
