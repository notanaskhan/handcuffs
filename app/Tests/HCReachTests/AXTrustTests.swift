import Foundation
import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

/// fix-ax-trust (batch A "F029 Accessibility off"): an untrusted process gets the grant-Accessibility path
/// whatever error AX hands it, never `off_space`. Fakes only: the OS calls are closures.
final class ScriptedAX {
    var trust: [Bool]
    var timeoutCode: Int32
    var readResult: (code: Int32, count: Int)
    private(set) var trustReads = 0
    private(set) var timeoutSets = 0
    private(set) var reads = 0

    init(trust: [Bool], timeoutCode: Int32 = AXCode.success, read: (code: Int32, count: Int) = (0, 1)) {
        self.trust = trust
        self.timeoutCode = timeoutCode
        self.readResult = read
    }

    func run() throws(AXCountError) -> Int {
        try AXCountRead.count(
            trusted: {
                defer { trustReads += 1 }
                return trust[min(trustReads, trust.count - 1)]
            },
            setTimeout: {
                timeoutSets += 1
                return timeoutCode
            },
            read: {
                reads += 1
                return readResult
            })
    }
}

/// An `AXWindowCounter` that runs the real decision flow over scripted OS calls.
struct ScriptedCounter: AXWindowCounter {
    let ax: ScriptedAX
    func axWindowCount(pid: Int32, timeout: Double) throws(AXCountError) -> Int { try ax.run() }
}

/// Codes an untrusted caller might get back (27.2 gives one that is not `kAXErrorAPIDisabled`).
private let failureCodes: [Int32] = [
    AXCode.cannotComplete, -25_200, -25_201, -25_202, -25_208, AXCode.apiDisabled,
]

extension HCReachTests {
    @Test func untrustedUpFrontMakesNoAXCall() {
        let ax = ScriptedAX(trust: [false])
        #expect(throws: AXCountError.apiDisabled) { try ax.run() }
        #expect(ax.timeoutSets == 0 && ax.reads == 0 && ax.trustReads == 1)
    }

    @Test(arguments: failureCodes)
    func countFailureWhileUntrustedIsNotTrusted(code: Int32) {
        // Trust read true first (stale or racing), false once the count has failed.
        let ax = ScriptedAX(trust: [true, false], read: (code, 0))
        #expect(throws: AXCountError.apiDisabled) { try ax.run() }
        #expect(ax.trustReads <= 2)
    }

    @Test(arguments: failureCodes)
    func timeoutSetFailureWhileUntrustedIsNotTrusted(code: Int32) {
        let ax = ScriptedAX(trust: [true, false], timeoutCode: code)
        #expect(throws: AXCountError.apiDisabled) { try ax.run() }
        #expect(ax.reads == 0)
    }

    @Test func trustedFailureKeepsItsCode() {
        let ax = ScriptedAX(trust: [true], read: (AXCode.cannotComplete, 0))
        #expect(throws: AXCountError.failed(AXCode.cannotComplete)) { try ax.run() }
        let timeout = ScriptedAX(trust: [true], timeoutCode: -25_201)
        #expect(throws: AXCountError.failed(-25_201)) { try timeout.run() }
    }

    @Test func apiDisabledCodeIsNotTrustedEvenWhenTrustSaysYes() {
        // From macOS 27.3 trust can be per app: AXIsProcessTrusted true, this app refused.
        let ax = ScriptedAX(trust: [true], read: (AXCode.apiDisabled, 0))
        #expect(throws: AXCountError.apiDisabled) { try ax.run() }
    }

    @Test func trustedCountsAreUnchanged() throws {
        #expect(try ScriptedAX(trust: [true], read: (0, 3)).run() == 3)
        #expect(try ScriptedAX(trust: [true], read: (0, -2)).run() == 0)
        #expect(try ScriptedAX(trust: [true], read: (AXCode.attributeUnsupported, 9)).run() == 0)
        #expect(try ScriptedAX(trust: [true], read: (AXCode.noValue, 9)).run() == 0)
        let ax = ScriptedAX(trust: [true], read: (0, 2))
        _ = try ax.run()
        #expect(ax.trustReads == 1 && ax.timeoutSets == 1 && ax.reads == 1)
    }

    /// The batch A bug end to end: untrusted + a non-APIDisabled error is `accessibilityNotTrusted`, not
    /// `off_space`, through `Reach.check` (identity checks still come first).
    @Test func untrustedReachCheckThrowsNotTrusted() throws {
        let ws = workspace([window(onScreen: true)])
        for trust in [[false], [true, false]] {
            let ax = ScriptedAX(trust: trust, read: (AXCode.cannotComplete, 0))
            #expect(throws: ReachError.accessibilityNotTrusted) {
                try Reach.check(pid: notesPID, bundleID: notesID, workspace: ws, ax: ScriptedCounter(ax: ax))
            }
        }
        let trusted = ScriptedAX(trust: [true], read: (AXCode.cannotComplete, 0))
        let result = try Reach.check(
            pid: notesPID, bundleID: notesID, workspace: ws, ax: ScriptedCounter(ax: trusted))
        #expect(result.code == .offSpace)
        let gone = ScriptedAX(trust: [false])
        let missing = FakeWorkspace(apps: [], windows: [], stageManager: false)
        let notRunning = try Reach.check(
            pid: notesPID, bundleID: notesID, workspace: missing, ax: ScriptedCounter(ax: gone))
        #expect(notRunning.code == .notRunning && gone.trustReads == 0)
    }

    /// The real counter routes through `AXCountRead` and reads trust with the non-prompting call only.
    @Test func realCounterUsesTheTrustFlow() throws {
        let name = "Real" + "AXCounter"
        let text = try ReachPaths.read(ReachPaths.sources.appendingPathComponent("\(name).swift"))
        let code = text.split(separator: "\n", omittingEmptySubsequences: false)
            .map { line in line.range(of: "//").map { String(line[..<$0.lowerBound]) } ?? String(line) }
            .joined(separator: "\n").filter { !$0.isWhitespace }
        #expect(code.contains("AXCountRead.count("))
        #expect(code.contains("trusted:{AXIsProcessTrusted()}"))
        #expect(!code.contains("AXIsProcessTrusted" + "WithOptions"))
        #expect(!code.contains("throwSelf.error"))
    }
}
