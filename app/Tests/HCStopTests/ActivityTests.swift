import Foundation
import HCStop
import HCStopTestSupport
import Testing

/// vision-p2 (ADR 0076): the tap reports user activity (keys, clicks, moves, scrolls) for the computer-use yield;
/// our own events (our pid, or our `EventMarker`) never count, and nothing here changes the stop.
extension HCStopTests {
    @Test func activityHookSeesUserInputButNotOurs() throws {
        let rig = Rig()
        let seen = Recorder<UserInputKind>()
        let takeovers = Recorder<Bool>()
        rig.controller.onActivity = { seen.append($0) }
        rig.controller.onUserInput = { takeovers.append(true) }
        try rig.controller.start()
        let own = Int64(getpid())
        rig.tap.deliver(.pointer(sourcePID: 5))
        rig.tap.deliver(.pointer(sourcePID: own))
        rig.tap.deliver(.mouseDown(sourcePID: 5))
        rig.tap.deliver(.keyDown(KeyDown(keycode: 0, autorepeat: true, sourcePID: 5)))
        rig.tap.deliver(.keyDown(KeyDown(keycode: 0, autorepeat: false, sourcePID: own)))
        #expect(seen.values == [.mouse, .mouse, .key])
        // the F053 takeover is unchanged: a click only (moves and auto-repeats never take over)
        #expect(takeovers.values == [true])
        #expect(rig.stops.values.isEmpty)
    }
}
