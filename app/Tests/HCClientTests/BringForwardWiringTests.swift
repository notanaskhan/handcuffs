import Foundation
import HCAccess
import HCAccessTestSupport
import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

@testable import HCClient

/// F052/F053 wiring (contract docs/sprints/F053.md Rev 1 § 2.2, Rev 3 § 3.11): the real client's bring-forward
/// handler runs the full ladder on the process's own gates (no constant `isArmed`/`verify` any more), and the
/// focus lease, hold slot, arm tag and sleep gap exist once per process, shared with the act path.
/// Each scan is a pure function with a planted test.
extension HCClientTests {
    /// Files under app/Sources that construct `token` (comments stripped, strings kept).
    static func builders(_ token: String, _ files: [SourceFile]) -> Set<String> {
        Set(files.filter { SwiftSource.code($0.text, keepStrings: true).contains(token) }.map(\.path))
    }

    /// The F053 single-construction rules over app/Sources.
    static func onceViolations(_ files: [SourceFile]) -> [String] {
        let rules: [(token: String, allowed: Set<String>)] = [
            ("Focus" + "Lease(", ["HCClient/ClientApp.swift"]),
            ("Hold" + "Slot(", ["HCClient/ClientApp.swift"]),
            // live map smoke probe: its own process (an executable, never bundled), its own arm tag
            ("Arm" + "Tag(", ["HCClient/ClientApp.swift", "hc-map-check/MapProbe.swift"]),
            ("Sleep" + "Gap(", ["HCClient/ClientApp.swift"]),
            ("Hold" + "Record(", ["HCReach/BringForward.swift"]),
        ]
        var found: [String] = []
        for rule in rules {
            let hits = builders(rule.token, files)
            if !hits.isSubset(of: rule.allowed) {
                found.append("\(rule.token) in \(hits.subtracting(rule.allowed).sorted())")
            }
        }
        for rule in rules.prefix(4) {
            let count =
                files.first { $0.path == "HCClient/ClientApp.swift" }
                .map { SwiftSource.code($0.text).components(separatedBy: rule.token).count - 1 } ?? 0
            if count != 1 { found.append("\(rule.token) built \(count) times in ClientApp") }
        }
        return found
    }

    @Test func focusLeaseBuiltOnce() throws {
        let sources = ClientPaths.app.appendingPathComponent("Sources")
        #expect(Self.onceViolations(try SwiftSource.files(under: sources)) == [])
    }

    @Test func plantedSecondBuildersAreCaught() throws {
        let sources = ClientPaths.app.appendingPathComponent("Sources")
        let real = try SwiftSource.files(under: sources)
        let planted =
            real + [
                SourceFile(path: "HCClient/Sneaky.swift", text: "let l = Focus" + "Lease()\n"),
                SourceFile(path: "HCClient/Other.swift", text: "let r = Hold" + "Record(agent: a)\n"),
            ]
        #expect(Self.onceViolations(planted).count == 2)
    }

    @Test func theWiringHasNoConstantGates() throws {
        let code = LifecycleGuardrailTests.stripComments(
            try ClientPaths.read(ClientPaths.sources.appendingPathComponent("BringForwardWiring.swift")))
        #expect(!code.contains("func isArmed"))
        #expect(!code.contains("func verify"))
        #expect(!code.contains(".badTicket"))
        #expect(code.contains("verifier.verify($0)"))
        #expect(code.contains("arming: parts.arming") && code.contains("armTag: parts.armTag"))
        #expect(code.contains("replay: ReplayWindow()"))  // its own window, never the act path's
        #expect(code.contains("secureInput: { " + "Real" + "SecureInput.isOn() }"))
    }

    @Test func clientAppWiresTheHandlerAndTheAbort() throws {
        let code = LifecycleGuardrailTests.stripComments(
            try ClientPaths.read(ClientPaths.sources.appendingPathComponent("ClientApp.swift")))
        #expect(code.contains("BringForwardWiring.live("))
        #expect(code.contains("bringForward.handle(message)"))
        #expect(code.contains("bringForward.abort()"))
        #expect(code.contains("privacy: privacyMirror"))
        #expect(code.contains("lease: focusLease, hold: holdSlot"))
        #expect(code.contains("bringForwardInProgress: { bringForward.inProgress }"))
    }

    @Test func theObserveLatchIsMirroredForBringForward() throws {
        let scene = Scene()
        let mirror = PrivacyMirror(PrivateLatch())
        let outbox = Outbox()
        let service = ObserveService(
            workspace: scene.workspace, counter: scene.counter, backend: scene.backend,
            clock: ContinuousClock(),
            send: { outbox.send($0) }, terminate: { outbox.terminate($0) }, privacyMirror: mirror)
        #expect(mirror.state == .off)
        _ = observeResult(service, try privateBody(privateApp: appID))
        #expect(mirror.state == .app(appID))
        // Seeded from the env latch the brain sets at spawn.
        let seeded = PrivacyMirror(PrivateLatch(environment: [PrivateLatch.environmentKey: "bad id!"]))
        #expect(seeded.state == .invalid)
    }

    @Test func everyObserveRunsTheFrontWatch() throws {
        let scene = Scene()
        let outbox = Outbox()
        let service = ObserveService(
            workspace: scene.workspace, counter: scene.counter, backend: scene.backend,
            clock: ContinuousClock(), send: { outbox.send($0) }, terminate: { outbox.terminate($0) })
        let count = Counter()
        service.frontWatch = { count.bump() }
        _ = observeResult(service, try privateBody(privateApp: nil))
        #expect(count.value == 1)
    }
}

/// A thread-safe tally for a callback.
final class Counter: @unchecked Sendable {
    private let lock = NSLock()
    private var count = 0
    func bump() { lock.withLock { count += 1 } }
    var value: Int { lock.withLock { count } }
}
