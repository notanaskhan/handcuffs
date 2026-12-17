import AppKit
import Darwin
import Foundation
import HCInput
import HCInputTestSupport
import Testing

@testable import HCClient

/// F033 Rev 3 item 8: the cost of a journaled `down` under the ledger lock: JSON encode, write and rename,
/// and the cold first-per-pid `NSRunningApplication` lookup (a read-only lookup of this test process, the
/// same call the real workspace makes; no TCC). The numbers are printed for the build commit; the bar is
/// p95 <= 2 ms, judged from them. Only a loose ceiling is asserted, so machine load can't flake it.
@Suite(.serialized) struct JournalPerfTests {
    @Test func journaledDownCost() throws {
        let dir = TempDir()
        let store = HeldInputStore(directory: dir.path)
        let identity: @Sendable (Int32) -> AppIdentity? = { pid in
            NSRunningApplication(processIdentifier: pid).map {
                AppIdentity(bundle: $0.bundleIdentifier, launchMs: $0.launchDate.map(ProcessFacts.millis))
            }
        }
        let me = getpid()
        // Cold: a fresh journal per down, so every sample includes the first-per-pid lookup.
        var cold: [Double] = []
        for _ in 0..<200 {
            let journal = HeldInputJournal(
                store: store, writer: .init(pid: 1, startMs: 1), isLive: { true },
                identity: identity)
            let ledger = HeldLedger(
                sink: FakeEventSink(), processStart: FakeProcessStarts.alwaysRunning, journal: journal)
            cold.append(Self.timed { #expect(ledger.down(.key(0), pid: me, agent: testAgent) == .posted) })
            ledger.releaseAll()
        }
        // Warm: one journal, a growing snapshot (up to 50 held), the identity cached.
        var warm: [Double] = []
        let journal = HeldInputJournal(
            store: store, writer: .init(pid: 1, startMs: 1), isLive: { true },
            identity: identity)
        for _ in 0..<4 {
            let ledger = HeldLedger(
                sink: FakeEventSink(), processStart: FakeProcessStarts.alwaysRunning, journal: journal)
            for key in 0..<60 where !HeldInput.modifierKeycodes.contains(UInt16(key)) {
                warm.append(Self.timed { ledger.down(.key(UInt16(key)), pid: me, agent: testAgent) })
            }
            ledger.releaseAll()
        }
        let (p50, p95, max) = Self.stats(cold)
        let (w50, w95, wmax) = Self.stats(warm)
        print(
            String(
                format: "F033 journaled down (cold lookup): n=%d p50=%.3f ms p95=%.3f ms max=%.3f ms",
                cold.count,
                p50, p95, max))
        print(
            String(
                format: "F033 journaled down (warm): n=%d p50=%.3f ms p95=%.3f ms max=%.3f ms", warm.count,
                w50, w95,
                wmax))
        #expect(p95 < 50)
        #expect(w95 < 50)
    }

    static func timed(_ body: () -> Void) -> Double {
        let start = DispatchTime.now().uptimeNanoseconds
        body()
        return Double(DispatchTime.now().uptimeNanoseconds - start) / 1e6
    }

    static func stats(_ samples: [Double]) -> (Double, Double, Double) {
        let sorted = samples.sorted()
        return (sorted[sorted.count / 2], sorted[sorted.count * 95 / 100], sorted.last ?? 0)
    }
}
