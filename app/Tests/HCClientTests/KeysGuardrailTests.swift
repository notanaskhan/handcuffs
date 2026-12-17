import Foundation
import Testing

/// F064 guardrails (contract § 3.1, Rev 2 R4).
/// - G-K1: every `processStart:` given to a ledger, the stop ledger or the crash replay is the real
///   three-way read. A constant start would turn off the reused-pid check.
/// - The ledger's test seam is never called from the sources.
/// - G-K2: the ladder consults both combo lists, and only `ReservedShortcuts.swift` builds entries.
struct KeysGuardrailTests {
    static var sources: URL { ClientPaths.app.appendingPathComponent("Sources") }
    static let calls = [
        "StopRelease.ledger(", "HeldLedger(", ".restoring(", "CrashReplay.Context(", "AXFlagReplay.Context(",
    ]
    static let allowed = ["ProcessFacts.processStart(pid:)", "{ProcessFacts.processStart(pid:$0)}"]
    /// Plain forwarding of the parameter, only where the parameter is declared.
    static let forwarding: [String: String] = [
        "HCInput/HeldLedger.swift": "processStart", "HCClient/StopRelease.swift": "processStart",
        "HCClient/CrashReplay.swift": "context.processStart",
    ]

    /// The `processStart:` argument of each listed call in `squeezed` code (nil when the call has none).
    static func arguments(in squeezed: String) -> [String?] {
        let chars = Array(squeezed)
        var found: [String?] = []
        for call in calls {
            var search = squeezed.startIndex
            while let range = squeezed.range(of: call, range: search..<squeezed.endIndex) {
                search = range.upperBound
                let open = squeezed.distance(from: squeezed.startIndex, to: range.upperBound) - 1
                found.append(argument(chars, open: open))
            }
        }
        return found
    }

    /// Walks the call's parentheses from `open` and returns its depth-1 `processStart:` argument.
    static func argument(_ chars: [Character], open: Int) -> String? {
        var depth = 0
        var index = open
        let label = Array("processStart:")
        while index < chars.count {
            let char = chars[index]
            if "([{".contains(char) { depth += 1 }
            if ")]}".contains(char) {
                depth -= 1
                if depth == 0 { return nil }
            }
            let atLabel =
                depth == 1 && index + label.count <= chars.count
                && Array(chars[index..<index + label.count]) == label
                && (index == 0 || "(,".contains(chars[index - 1]))
            if atLabel {
                var end = index + label.count
                var inner = 0
                while end < chars.count {
                    let next = chars[end]
                    if "([{".contains(next) { inner += 1 }
                    if ")]}".contains(next) {
                        if inner == 0 { break }
                        inner -= 1
                    }
                    if next == ",", inner == 0 { break }
                    end += 1
                }
                return String(chars[(index + label.count)..<end])
            }
            index += 1
        }
        return nil
    }

    static func violations(_ files: [SourceFile]) -> [String] {
        var found: [String] = []
        for file in files {
            for argument in arguments(in: SwiftSource.squeezed(file.text)) {
                guard let argument else { continue }  // a declaration, or a call without it (won't compile)
                if allowed.contains(argument) || forwarding[file.path] == argument { continue }
                found.append("\(file.path): processStart: \(argument)")
            }
        }
        return found
    }

    @Test func everyLedgerGetsTheRealProcessStart() throws {
        let files = try SwiftSource.files(under: Self.sources)
        #expect(Self.violations(files) == [])
        let app = try #require(files.first { $0.path == "HCClient/ClientApp.swift" })
        #expect(
            SwiftSource.squeezed(app.text).components(
                separatedBy: "processStart:ProcessFacts.processStart(pid:)"
            )
            .count == 4)  // the stop ledger, the crash replay and the AX flag replay (security review d)
    }

    @Test func plantedConstantStartsAreCaught() {  // K15
        let planted = [
            "let l = StopRelease.ledger(sink: s, latch: l, processStart: { _ in .started(0) })",
            "let l = HeldLedger(sink: s, processStart: { _ in 0 })",
            "let f = ProcessFacts.processStart\nlet l = StopRelease.ledger(sink: s, latch: l, processStart: f)",
            "CrashReplay.Context(store: s, processStart: { _ in .unknown }, identity: i)",
            "let l = HeldLedger.restoring(e, stamps: [:], processStart: { pid in .started(Int64(pid)) }, sink: s)",
        ]
        for text in planted {
            let file = SourceFile(path: "HCClient/ClientApp.swift", text: text)
            #expect(Self.violations([file]).count == 1, "\(text)")
        }
        let fine = SourceFile(
            path: "HCClient/ClientApp.swift",
            text: "StopRelease.ledger(sink: s, latch: l, processStart: ProcessFacts.processStart(pid:))")
        #expect(Self.violations([fine]).isEmpty)
    }

    @Test func theProcessStartParameterHasNoDefault() throws {
        let files = try SwiftSource.files(under: Self.sources)
        for path in ["HCInput/HeldLedger.swift", "HCClient/StopRelease.swift"] {
            let file = try #require(files.first { $0.path == path })
            let code = SwiftSource.squeezed(file.text)
            #expect(code.contains("processStart:@escaping@Sendable(Int32)->ProcessStart"), "\(path)")
            #expect(!code.contains("->ProcessStart="), "\(path)")
        }
    }

    @Test func theLedgerTestSeamIsNeverCalledFromTheSources() throws {
        let files = try SwiftSource.files(under: Self.sources)
        let callers = files.filter { file in
            let code = SwiftSource.squeezed(file.text)
            return code.replacingOccurrences(of: "funcinsertForTesting(", with: "").contains(
                "insertForTesting(")
        }
        #expect(callers.map(\.path) == [])
    }

    @Test func theLadderConsultsBothComboLists() throws {
        let files = try SwiftSource.files(under: Self.sources)
        let checks = try #require(files.first { $0.path == "HCClient/ActChecks.swift" })
        let code = SwiftSource.squeezed(checks.text)
        #expect(code.contains("SystemCombos.isSystem(") && code.contains("ReservedShortcuts.isReserved("))
        let builders = files.filter { SwiftSource.squeezed($0.text).contains("Entry(keycode:") }
        #expect(builders.map(\.path) == ["HCInput/ReservedShortcuts.swift"])
    }

    /// Security review a: the executor pins the start a down returned, never a later `ledger.held` snapshot
    /// (an entry released or purged in between would pin nothing).
    @Test func theExecutorNeverPinsFromALedgerSnapshot() throws {
        let files = try SwiftSource.files(under: Self.sources)
        let executor = try #require(files.first { $0.path == "HCClient/ActExecutor.swift" })
        let code = SwiftSource.squeezed(executor.text)
        #expect(!code.contains("ledger.held"))
        #expect(code.contains("started:&stamp)") && code.contains("pinned=stamp"))
    }

    /// Security review g: the ledger's test seam is compiled only in debug builds.
    @Test func theLedgerTestSeamIsDebugOnly() throws {
        let files = try SwiftSource.files(under: Self.sources)
        let ledger = try #require(files.first { $0.path == "HCInput/HeldLedger.swift" })
        let code = SwiftSource.squeezed(ledger.text)
        #expect(code.contains("#ifDEBUGfuncinsertForTesting("))
    }
}
