// swift-tools-version: 6.1
// handcuffs client (plan.md section 2.2). Targets are added with their features.
import PackageDescription

let package = Package(
    name: "handcuffs",
    platforms: [.macOS("26.0")],
    targets: [
        // Schema/ is a byte-for-byte copy of protocol/schema (tests/contract/test_swift_schema_copy.py).
        .target(name: "HCProtocol", resources: [.copy("Schema")]),
        .testTarget(name: "HCProtocolTests", dependencies: ["HCProtocol"]),
        // Needs app/.build/protocol-corpus.jsonl from tools/gen_protocol_corpus.py (make test-client).
        .testTarget(name: "HCProtocolCorpusTests", dependencies: ["HCProtocol"]),
        // F021 client transport (ADR 0004): Foundation/Darwin only.
        .target(name: "HCBridge", dependencies: ["HCProtocol"]),
        // F029: hc-client's entry is HCClient (observe handler: Reach, then the walk, then the observation).
        .executableTarget(name: "hc-client", dependencies: ["HCClient"]),
        // Depends on hc-client so the binary is built for the subprocess test.
        .testTarget(name: "HCBridgeTests", dependencies: ["HCBridge", "HCProtocol", "hc-client"]),
        // F022 accessibility walk. Tests use FakeAXBackend only; RealAXBackend is compiled, never called.
        .target(name: "HCAccess", dependencies: ["HCProtocol"]),
        // F024: the fakes live here; only test targets may depend on it and no product exports it.
        .target(name: "HCAccessTestSupport", dependencies: ["HCAccess"]),
        .testTarget(
            name: "HCAccessTests", dependencies: ["HCAccess", "HCAccessTestSupport", "HCProtocol"],
            exclude: ["Trees"]),
        // F025: fingerprint and gen counter tests; phase B walks the fake backend.
        .testTarget(
            name: "HCAccessFingerprintTests", dependencies: ["HCAccess", "HCAccessTestSupport", "HCProtocol"]),
        // F027 fixture app: test-only, never depends on or is depended on by HC* targets.
        .target(name: "FixtureKit"),
        .executableTarget(
            name: "FixtureApp", dependencies: ["FixtureKit"], exclude: ["ELEMENTS.md"],
            resources: [.copy("form.html")]),
        .testTarget(name: "FixtureAppTests", dependencies: ["FixtureKit"]),
        // F026 reachability. HCProtocol only (never HCAccess); fakes live in a test-only support target.
        .target(name: "HCReach", dependencies: ["HCProtocol"]),
        .target(name: "HCReachTestSupport", dependencies: ["HCReach", "HCProtocol"]),
        .testTarget(name: "HCReachTests", dependencies: ["HCReach", "HCReachTestSupport", "HCProtocol"]),
        // F031 stop gesture. HCProtocol only; RealTapBackend is compiled, never run in tests.
        .target(name: "HCStop", dependencies: ["HCProtocol"]),
        .target(name: "HCStopTestSupport", dependencies: ["HCStop"]),
        .testTarget(name: "HCStopTests", dependencies: ["HCStop", "HCStopTestSupport", "HCProtocol"]),
        // F032 held key/button ledger. No dependencies; RealEventSink is compiled, never run in tests.
        .target(name: "HCInput"),
        .target(name: "HCInputTestSupport", dependencies: ["HCInput"]),
        .testTarget(name: "HCInputTests", dependencies: ["HCInput", "HCInputTestSupport"]),
        // F029 client session logic. HCAccess and HCReach still never import each other; only HCClient joins them.
        // F032: HCClient also joins HCStop and HCInput (StopRelease: the stop releases the held ledger).
        // F049: HCClient also joins HCTicket (the act path verifies every ticket before acting).
        // F069 (ADR 0049): HCClient also joins HCOverlay (the character cursor and the client's main thread).
        .target(
            name: "HCClient",
            dependencies: [
                "HCBridge", "HCAccess", "HCReach", "HCProtocol", "HCStop", "HCInput", "HCTicket", "HCAudio",
                "HCOverlay", "HCCapture",
            ]),
        // One line: the HCReach guardrail checks every line that names a test-support target.
        .testTarget(
            name: "HCClientTests",
            dependencies: [
                "HCAppCore", "HCClient", "HCOverlay", "HCBridge", "HCAccess", "HCReach", "HCProtocol",
                "HCStop", "HCInput", "HCTicket", "HCAccessTestSupport", "HCReachTestSupport",
                "HCStopTestSupport", "HCInputTestSupport", "HCAudio", "HCAudioTestSupport", "HCCapture",
            ]),
        // F069 character cursor overlay: HCProtocol only (AppKit renderers; the logic is AppKit-free and tested
        // without showing a window).
        .target(name: "HCOverlay", dependencies: ["HCProtocol"]),
        .testTarget(name: "HCOverlayTests", dependencies: ["HCOverlay", "HCProtocol"]),
        // F037 gate tickets: HCProtocol (canonical JSON), HCBridge (RedactedSecret, ticketKey) and CryptoKit.
        .target(name: "HCTicket", dependencies: ["HCProtocol", "HCBridge"]),
        .testTarget(name: "HCTicketTests", dependencies: ["HCTicket", "HCBridge", "HCProtocol"]),
        // F074 window capture. No dependencies; RealCaptureBackend is compiled, never run in tests.
        .target(name: "HCCapture"),
        .target(name: "HCCaptureTestSupport", dependencies: ["HCCapture"]),
        .executableTarget(name: "hc-capture-check", dependencies: ["HCCapture"]),
        .testTarget(
            name: "HCCaptureTests", dependencies: ["HCCapture", "HCCaptureTestSupport", "hc-capture-check"]),
        // F093 on-device STT (ADR 0016). HCProtocol only; the real audio and speech backends are compiled, never run in tests.
        .target(name: "HCAudio", dependencies: ["HCProtocol"]),
        .target(name: "HCAudioTestSupport", dependencies: ["HCAudio"]),
        .executableTarget(name: "hc-stt-check", dependencies: ["HCAudio"]),
        .testTarget(
            name: "HCAudioTests",
            dependencies: ["HCAudio", "HCAudioTestSupport", "HCProtocol", "hc-stt-check"]),
        // F065 Electron capability probe: the manual check tool and its self-made, AppKit-only stand-in app.
        .executableTarget(
            name: "hc-ax-probe-check", dependencies: ["HCClient", "HCAccess", "HCReach", "HCProtocol"]),
        // F186 batch B (docs/sprints/F186.md § 1.10): read-only focused-element probe, closed bundle list.
        .executableTarget(name: "hc-focus-probe", dependencies: ["HCAccess"]),
        .executableTarget(name: "ElectronLikeFixture"),
        // F101 menu-bar app (ADR 0032): a supervisor of one session tree; never HCClient/HCStop/HCInput/HCAccess
        // (G-A1). HCAppCore: logic, no AppKit; HCAppUI: AppKit renderers only; HCMenuBar: the app's entry.
        // HCClientTests also depends on HCAppCore: the app's Stop → client stop-path test joins them (test-only).
        .target(name: "HCAppCore", dependencies: ["HCProtocol"]),
        .target(name: "HCAppUI", dependencies: ["HCAppCore"]),
        .executableTarget(name: "HCMenuBar", dependencies: ["HCAppCore", "HCAppUI"]),
        // F153 batch B tool (ADR 0053): one fixed card in the real pop-up panel; posts nothing, never bundled.
        .executableTarget(name: "hc-card-check", dependencies: ["HCAppCore", "HCAppUI"]),
        .testTarget(name: "HCAppCoreTests", dependencies: ["HCAppCore", "HCProtocol"]),
        .testTarget(name: "HCAppUITests", dependencies: ["HCAppUI", "HCAppCore", "hc-card-check"]),
        // F035 manual check only: the real listen-only stop tap through StopTapMonitor; holds and posts nothing.
        .executableTarget(name: "hc-stop-check", dependencies: ["HCClient", "HCStop"]),
        // F052 bring-forward (ADR 0024): the batch A activation probe and manual check; never run by `make test`.
        .executableTarget(name: "hc-bring-check", dependencies: ["HCReach", "HCProtocol"]),
        // F049 V4: prints the client's uptime clock for the cross-language clock-domain contract test.
        .executableTarget(name: "hc-clock-check"),
        // F179 batch B manual check (read-only): pre-act reach, stage evidence, app language; never run by tests.
        .executableTarget(name: "hc-reach-check", dependencies: ["HCClient", "HCReach", "HCProtocol"]),
        // F191 batch B (docs/sprints/F191.md D17): read-only app catalog check; never bundled, never run by tests.
        .executableTarget(name: "hc-apps-check", dependencies: ["HCClient"]),
        // Live map smoke on self-made targets (tools/engine_smoke.sh); never bundled, never run by tests.
        .executableTarget(
            name: "hc-map-check",
            dependencies: ["HCClient", "HCAccess", "HCCapture", "HCInput", "HCProtocol", "HCReach", "HCStop"]),
    ]
)
