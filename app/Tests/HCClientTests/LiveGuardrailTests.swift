import Foundation
import Testing

/// F036 static checks (docs/sprints/F036.md § 5, Rev 2 items 3 and 11): one Live period per process, one place
/// each for the latch, the ledger and the Live state, a lock-free Live read, and a handler that can't post.
@Suite struct LiveGuardrailTests {
    static let fixIt = """
        Re-arming in one process needs: clear StopTapMonitor.endedLive and SessionGuard.releaseScheduled \
        (F035 e), a fresh BringForward engine (F052 Rev 5), releaseAll() on the old ledger before replacing it \
        (F032), and an ADR amending 0030.
        """

    static func tree() throws -> [(path: String, code: String)] { try LifecycleGuardrailTests.tree() }

    static func count(_ pattern: String, in code: String) -> Int {
        code.matches(of: try! Regex(pattern)).count
    }

    /// G9: exactly one `StopRelease.ledger(`, `LiveArming(` and `StopLatch(` in ClientApp's handlers closure;
    /// none elsewhere in HCClient or hc-client (StopRelease's factory body builds the HeldLedger; CrashReplay
    /// has its restoring ledger).
    @Test func oneLatchLedgerAndLiveStatePerProcess() throws {
        let client = try Self.tree().filter {
            $0.path.hasPrefix("HCClient/") || $0.path.hasPrefix("hc-client/")
        }
        let app = try #require(client.first { $0.path == "HCClient/ClientApp.swift" }).code
        let handlers = try #require(app.components(separatedBy: "HCBridge.HCClient.main(handlers:").last)
        let closure = try #require(handlers.components(separatedBy: "static func electronProbe").first)
        for pattern in [#"StopRelease\.ledger\s*\("#, #"LiveArming\s*\("#, #"StopLatch\s*\("#] {
            #expect(Self.count(pattern, in: closure) == 1, "\(pattern). \(Self.fixIt)")
            #expect(
                LifecycleGuardrailTests.hits(pattern, in: client) == ["HCClient/ClientApp.swift"],
                "\(Self.fixIt)")
        }
        #expect(
            LifecycleGuardrailTests.hits(#"HeldLedger\s*\("#, in: client) == ["HCClient/StopRelease.swift"])
        #expect(
            LifecycleGuardrailTests.hits(#"\.restoring\s*\("#, in: client) == ["HCClient/CrashReplay.swift"])
    }

    /// G9: nothing resets a StopLatch anywhere in app/Sources except its own definition.
    @Test func noLatchResetOutsideItsDefinition() throws {
        let hits = try Self.tree().filter { $0.code.contains(try! Regex(#"\.reset\s*\("#)) }.map(\.path)
        let latchUsers = try Self.tree().filter { $0.code.contains("StopLatch") || $0.code.contains("latch") }
        let resetting = latchUsers.filter { hits.contains($0.path) }.map(\.path)
        #expect(resetting.allSatisfy { $0 == "HCStop/StopLatch.swift" }, "\(resetting). \(Self.fixIt)")
        let latch = try #require(try Self.tree().first { $0.path == "HCStop/StopLatch.swift" }).code
        #expect(Self.count(#"func reset\s*\("#, in: latch) == 1)
    }

    /// G8: the Live read is lock-free.
    @Test func liveArmingHoldsNoLock() throws {
        let code = try #require(try Self.tree().first { $0.path == "HCClient/LiveArming.swift" }).code
        for banned in ["NSLock", "Mutex", "os_unfair_lock", ".sync", "withLock", "DispatchQueue"] {
            #expect(!code.contains(banned), "\(banned)")
        }
        #expect(code.contains("Atomic<UInt8>"))
    }

    /// G10: ClientApp gives the journal and the stop tap the same Live read; no constant `{ false }` is left.
    @Test func journalAndStopTapReadTheLiveState() throws {
        let app = try #require(try Self.tree().first { $0.path == "HCClient/ClientApp.swift" }).code
        let squeezed = app.filter { !$0.isWhitespace }
        #expect(!squeezed.contains("isLive:{false}"))
        #expect(squeezed.contains("letisLive:@Sendable()->Bool={arming.isLive}"))
        // HeldInputJournal, StopTapMonitor, (F049 security LOW 6) the held ledger and (F053) the hold slot.
        #expect(Self.count(#"isLive:\s*isLive"#, in: app) == 4)
        #expect(squeezed.contains("arming:arming)"))  // SessionGuard
        #expect(squeezed.contains("live.handle(message)"))
    }

    /// G11: only LiveHandler answers `arm`.
    @Test func armResultsAreBuiltOnlyByLiveHandler() throws {
        let hits = LifecycleGuardrailTests.hits(
            #"HCMessage\.armResult\s*\(|\.armResult\s*\(\s*tsNs"#, in: try Self.tree())
        #expect(hits == ["HCClient/LiveHandler.swift"])
    }

    /// G12: LiveHandler can't post or release by itself.
    @Test func liveHandlerHoldsNoSinkOrLedger() throws {
        let code = try #require(try Self.tree().first { $0.path == "HCClient/LiveHandler.swift" }).code
        for banned in [
            "EventSink", "HeldLedger", "postToPid", "CGEvent", "import HCInput",
            "releaseAll", ".down(", ".up(",
        ] {
            #expect(!code.contains(banned), "\(banned)")
        }
    }
}
