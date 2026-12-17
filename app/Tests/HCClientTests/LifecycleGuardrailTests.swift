import Foundation
import Testing

/// F033 static checks (contract "Static checks" and Rev 2 item 1): where signals, exits, latches, ledgers
/// and held-input file I/O may appear in production code, and that the replay can't press anything.
@Suite struct LifecycleGuardrailTests {
    static let sources = ClientPaths.app.appendingPathComponent("Sources")

    /// Every Swift file under app/Sources as (path relative to Sources, text with `//` comments removed).
    static func tree() throws -> [(path: String, code: String)] {
        let root = sources.path
        let enumerator = FileManager.default.enumerator(atPath: root)
        var files: [(String, String)] = []
        while let next = enumerator?.nextObject() as? String {
            guard next.hasSuffix(".swift") else { continue }
            let text = try String(contentsOfFile: root + "/" + next, encoding: .utf8)
            files.append((next, stripComments(text)))
        }
        return files.sorted { $0.0 < $1.0 }
    }

    static func stripComments(_ text: String) -> String {
        text.split(separator: "\n", omittingEmptySubsequences: false).map { line in
            line.range(of: "//").map { String(line[..<$0.lowerBound]) } ?? String(line)
        }.joined(separator: "\n")
    }

    /// Files whose code matches `pattern`.
    static func hits(_ pattern: String, in files: [(path: String, code: String)]) -> [String] {
        let regex = try! Regex(pattern)
        return files.filter { $0.code.contains(regex) }.map(\.path)
    }

    @Test func signalDispositionsOnlyInExitSignals() throws {
        let all = try Self.tree()
        // F074's manual capture tool (never run by `make test`, posts no input) ignores SIGINT and watches
        // it with a dispatch source: the same pattern, no handler function. Its exact line is pinned here.
        let tool = "hc-capture-check/main.swift"
        let toolCode = try #require(all.first { $0.path == tool }?.code)
        #expect(toolCode.components(separatedBy: "SIG_IGN").count == 2)
        #expect(toolCode.contains("signal(SIGINT, SIG_IGN)"))
        #expect(toolCode.contains("makeSignalSource(signal: SIGINT"))
        let files = all.filter { $0.path != tool }
        let only = ["HCClient/ExitSignals.swift"]
        #expect(Self.hits(#"(^|[^A-Za-z0-9_.])signal\s*\("#, in: files).isEmpty)
        #expect(Self.hits(#"Darwin\.signal\s*\("#, in: files) == only)
        #expect(Self.hits("SIG_IGN", in: files) == only)
        #expect(Self.hits("sigaction|SIG_DFL|sigset", in: all).isEmpty)
        #expect(Self.hits("sigaction|SIG_DFL|sigset|signal\\(\\s*[A-Z]+\\s*,\\s*\\{", in: files).isEmpty)
        let code = try #require(files.first { $0.path == only[0] }?.code)
        #expect(code.contains("makeSignalSource(signal:"))
        #expect(code.contains(".activate()"))
    }

    @Test func clientExitsOnlyThroughTheGuardWiring() throws {
        let client = try Self.tree().filter { $0.path.hasPrefix("HCClient/") }
        #expect(
            Self.hits(#"(^|[^A-Za-z0-9_])exit\s*\("#, in: client).sorted()
                == ["HCClient/ClientApp.swift", "HCClient/SessionGuard.swift"])
    }

    @Test func peerTimeoutIsNeverSetInProduction() throws {
        #expect(Self.hits(#"peerTimeout\s*="#, in: try Self.tree()).isEmpty)
    }

    @Test func oneLatchOneLedgerBuiltInKnownPlaces() throws {
        let client = try Self.tree().filter { $0.path.hasPrefix("HCClient/") }
        #expect(Self.hits(#"StopLatch\s*\("#, in: client) == ["HCClient/ClientApp.swift"])
        #expect(
            Self.hits(#"HeldLedger\s*\("#, in: client).sorted() == ["HCClient/StopRelease.swift"])
        #expect(Self.hits(#"\.restoring\s*\("#, in: client) == ["HCClient/CrashReplay.swift"])
    }

    @Test func heldInputFileIOOnlyInTheStoreAndTheEventLog() throws {
        let client = try Self.tree().filter { $0.path.hasPrefix("HCClient/") }
        #expect(
            Self.hits(#"\b(openat|renameat|unlinkat)\s*\("#, in: client).sorted()
                == ["HCClient/ClientEventLog.swift", "HCClient/HeldInputStore.swift"])
        #expect(Self.hits("held-input-", in: client) == ["HCClient/HeldInputStore.swift"])
    }

    // MARK: - The replay can't press anything (Rev 2 item 1)

    static let replayFiles = [
        "HCClient/CrashReplay.swift", "HCClient/HeldInputStore.swift", "HCClient/HeldInputCodec.swift",
    ]

    /// What a replay file must never contain: a press, a raw event, a post or the real sink.
    static func pressHits(_ code: String) -> [String] {
        let banned = [
            #"\.down\s*\("#, #"down\s*:\s*true"#, #"InputEvent\s*\("#, #"\.post\b"#, "postToPid",
            "Real" + "EventSink", #"\bsink\.\w+\s*\("#,
        ]
        return banned.filter { code.contains(try! Regex($0)) }
    }

    @Test func theReplayFilesConstructNoDown() throws {
        let files = try Self.tree()
        for path in Self.replayFiles {
            let code = try #require(files.first { $0.path == path }?.code, "\(path)")
            #expect(Self.pressHits(code).isEmpty, "\(path): \(Self.pressHits(code))")
        }
        let replay = try #require(files.first { $0.path == "HCClient/CrashReplay.swift" }?.code)
        let calls = Set(
            replay.matches(of: try! Regex(#"ledger\.(\w+)\s*\("#)).map { String(replay[$0.range]) })
        #expect(calls == ["ledger.releaseAll("])
        #expect(replay.contains("HeldLedger.restoring("))
    }

    @Test func plantedPressesInACopyOfTheReplayAreCaught() throws {
        let path = Self.sources.appendingPathComponent("HCClient/CrashReplay.swift").path
        let code = Self.stripComments(try String(contentsOfFile: path, encoding: .utf8))
        for planted in [
            "ledger.down(.key(1), pid: 1, agent: \"agt_x\")",
            "InputEvent(input: .key(1), down: true, flags: [], location: nil, pid: 1)",
            "context.sink.post(event)",
        ] {
            #expect(!Self.pressHits(code + "\n" + planted).isEmpty, "\(planted)")
        }
    }
}
