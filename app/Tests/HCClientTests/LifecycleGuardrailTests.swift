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
        // F101: the menu-bar app ignores SIGPIPE, SIGTERM, SIGINT and SIGHUP and watches the last three with
        // dispatch sources (they start its bounded quit). Its exact lines are pinned here too.
        let app = "HCMenuBar/AppSignals.swift"
        let appCode = try #require(all.first { $0.path == app }?.code)
        #expect(appCode.components(separatedBy: "SIG_IGN").count == 2)
        #expect(appCode.contains("Darwin.signal(number, SIG_IGN)"))
        #expect(appCode.contains("makeSignalSource(signal: number"))
        // F159: the quit runs from the run loop, never inside the source's main-queue block (that deadlocked
        // AppKit's .terminateLater wait, so SIGTERM never quit the app).
        #expect(appCode.contains("RunLoop.main.perform(inModes: [.default])"))
        let files = all.filter { $0.path != tool && $0.path != app }
        let only = ["HCClient/ExitSignals.swift"]
        #expect(Self.hits(#"(^|[^A-Za-z0-9_.])signal\s*\("#, in: files).isEmpty)
        #expect(Self.hits(#"Darwin\.signal\s*\("#, in: files) == only)
        #expect(Self.hits("SIG_IGN", in: files) == only)
        #expect(Self.hits("sigaction|SIG_DFL|sigset", in: all).isEmpty)
        #expect(Self.hits("sigaction|SIG_DFL|sigset|signal\\(\\s*[A-Z]+\\s*,\\s*\\{", in: files).isEmpty)
        let code = try #require(files.first { $0.path == only[0] }?.code)
        #expect(code.contains("makeSignalSource(signal:"))
        #expect(code.contains(".activate()"))
        // Every disposition call outside the pin ignores the signal: no handler function, ever.
        for file in files {
            #expect(Self.badSignalCalls(file.code).isEmpty, "\(file.path): \(Self.badSignalCalls(file.code))")
            let calls = Self.signalCalls(file.code).count
            #expect(calls == file.code.components(separatedBy: "SIG_IGN").count - 1, "\(file.path)")
        }
    }

    @Test func aPlantedSignalHandlerFunctionIsCaught() throws {
        let path = Self.sources.appendingPathComponent("HCClient/ExitSignals.swift").path
        let code = Self.stripComments(try String(contentsOfFile: path, encoding: .utf8))
        #expect(Self.badSignalCalls(code).isEmpty)
        let planted =
            code + "\nprivate func onTerm(_ s: Int32) { _exit(143) }\n"
            + "func plant(signal: Int32) { Darwin.signal(signal, onTerm) }\n"
        #expect(Self.badSignalCalls(planted) == ["Darwin.signal(signal, onTerm)"])
        #expect(Self.signalCalls(planted).count != planted.components(separatedBy: "SIG_IGN").count - 1)
        #expect(Self.badSignalCalls("signal(SIGTERM, { _ in })") == ["signal(SIGTERM, { _ in })"])
        #expect(Self.badSignalCalls("ready.signal()").isEmpty)
    }

    /// Every `signal(` / `Darwin.signal(` call (not `x.signal(` on another type) with its argument text.
    static func signalCalls(_ code: String) -> [(text: String, args: [String])] {
        let regex = try! Regex(#"(Darwin\.|^|[^A-Za-z0-9_.])signal\s*\("#)
        return code.matches(of: regex).map { match in
            let matched = code[match.range]
            let start =
                matched.hasPrefix("Darwin.") || matched.hasPrefix("signal")
                ? match.range.lowerBound : code.index(after: match.range.lowerBound)
            var depth = 1
            var index = match.range.upperBound
            var args: [String] = []
            var current = ""
            while index < code.endIndex, depth > 0 {
                let char = code[index]
                if "([{".contains(char) { depth += 1 }
                if ")]}".contains(char) { depth -= 1 }
                if depth == 1, char == "," {
                    args.append(current.trimmingCharacters(in: .whitespacesAndNewlines))
                    current = ""
                } else if depth > 0 {
                    current.append(char)
                }
                index = code.index(after: index)
            }
            args.append(current.trimmingCharacters(in: .whitespacesAndNewlines))
            return (String(code[start..<index]), args)
        }
    }

    /// Calls whose second argument isn't exactly `SIG_IGN`.
    static func badSignalCalls(_ code: String) -> [String] {
        signalCalls(code).filter { $0.args.count != 2 || $0.args[1] != "SIG_IGN" }.map(\.text)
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
        // F065: the AX flag record's name lives in its journal; only the store's raw writes fsync.
        #expect(Self.hits("ax-flags-", in: try Self.tree()) == ["HCClient/AXFlagJournal.swift"])
        // F154: the app's routing.toml writer (HCAppCore, atomic temp + rename) is the one other fsync.
        #expect(
            Self.hits(#"\bfsync\s*\("#, in: try Self.tree()).sorted()
                == ["HCAppCore/RoutingWriter.swift", "HCClient/HeldInputStore.swift"])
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
