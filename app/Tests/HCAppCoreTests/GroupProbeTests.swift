import Darwin
import Testing

@testable import HCAppCore

/// F101 Rev 3 (M44): group emptiness from `killpg(pgid, 0)`'s errno and whether the leader's exit fired.
/// Only ESRCH, or EPERM after the leader exited, is gone; everything else is alive (fail closed).
@Suite struct GroupProbeTests {
    @Test(arguments: [false, true])
    func theTable(leaderExited: Bool) {
        #expect(GroupProbe.state(errno: 0, leaderExited: leaderExited) == .alive)
        #expect(GroupProbe.state(errno: ESRCH, leaderExited: leaderExited) == .gone)
        #expect(GroupProbe.state(errno: EPERM, leaderExited: leaderExited) == (leaderExited ? .gone : .alive))
        for other in [EINVAL, EINTR, EAGAIN, Int32(9999)] {
            #expect(GroupProbe.state(errno: other, leaderExited: leaderExited) == .alive)
        }
    }
}
