import Foundation
import Testing

@testable import HCAppCore

/// F101: the indicator rule (exhaustive), the menu model, sanitising, signing info, the app-channel codec.
@Suite struct ModelTests {
    // --- ModeIndicator (test step 3, I2) ------------------------------------------------------------------

    @Test(arguments: [false, true], [false, true])
    func theRuleOverEveryInput(anyLiveReport: Bool, confirmedGone: Bool) {
        var facts = TreeFacts(
            spec: SessionSpec(brain: BrainLocation(path: "/x"), env: BrainEnvironment(from: [:])))
        #expect(!facts.liveCapable)  // there is no Live-capable spec in F101
        if anyLiveReport { facts.saw(mode: .live) }
        let mode = ModeIndicator.mode(facts, confirmedGone: confirmedGone)
        #expect(mode == (anyLiveReport && !confirmedGone ? .live : .rehearsal))
        #expect(ModeIndicator.mode(nil, confirmedGone: confirmedGone) == .rehearsal)
    }

    @Test func aReportNeverLowersIt() {  // M6
        var facts = TreeFacts(
            spec: SessionSpec(brain: BrainLocation(path: "/x"), env: BrainEnvironment(from: [:])))
        facts.saw(mode: .live)
        facts.saw(mode: .rehearsal)
        #expect(ModeIndicator.mode(facts, confirmedGone: false) == .live)
    }

    @Test func nothingInTheAppReadsOrWritesTheMode() throws {  // G-A4, M8: relaunch is always Rehearsal
        for file in try AppSources.files(in: ["HCAppCore", "HCAppUI", "HCMenuBar"]) {
            // F180: AppSettings (in NSTaskWorkspace.swift) stores the task bar shortcut and refuses every other
            // key (pinned by TaskBarGuardrailTests.gT3NoPersistence); the mode is never one of them.
            let settings = file.path == "HCMenuBar/NSTaskWorkspace.swift"
            if settings { #expect(!file.code.lowercased().contains("mode"), "\(file.path)") }
            for banned in ["UserDefaults", "NSUserDefaults", "CFPreferences", "@AppStorage", "write(to:"]
            where !(settings && banned == "UserDefaults") {
                #expect(!file.code.contains(banned), "\(file.path): \(banned)")
            }
        }
    }

    // --- MenuModel ------------------------------------------------------------------------------------------

    static let phases: [SessionHost.Phase] = [
        .starting, .ready, .working(app: "Notes"), .stopping, .failed(.noBrain), .failed(.wontStart),
        .otherSession, .quitting,
    ]

    @Test(arguments: phases)
    func stopIsAlwaysPresentEnabledAndFirstAfterTheStatusLines(_ phase: SessionHost.Phase) {  // M22
        for mode in Mode.allCases {
            let model = MenuModel(
                SessionHost.Snapshot(phase: phase, mode: mode, agentName: nil, unexpectedLive: false),
                build: "x")
            let stops = model.items.filter { $0.action == .stop }
            #expect(stops.count == 1 && stops[0].enabled && stops[0].title == AppText.stop)
            #expect(model.items.last?.action == .quit)
            let stopIndex = model.items.firstIndex { $0.action == .stop }!
            #expect(model.items[..<stopIndex].allSatisfy { $0.action == .none || $0.action == .retry })
            #expect(model.items[1].title == (mode == .live ? AppText.liveLine : AppText.rehearsalLine))
        }
    }

    @Test func firstLaunchMenuSaysRehearsal() {
        let model = MenuModel(.initial, build: "ad-hoc signed")
        #expect(
            model.items.map(\.title).prefix(3) == [
                AppText.defaultAgent, AppText.rehearsalLine, AppText.starting,
            ])
        #expect(model.mode == .rehearsal)
    }

    @Test func failuresOfferRetry() {
        let model = MenuModel(
            SessionHost.Snapshot(
                phase: .failed(.wontStart), mode: .rehearsal, agentName: nil, unexpectedLive: false),
            build: "x")
        #expect(model.items.contains { $0.action == .retry && $0.enabled })
    }

    // --- sanitising (M23, M41) ------------------------------------------------------------------------------

    @Test(arguments: [
        "\u{202A}", "\u{202B}", "\u{202C}", "\u{202D}", "\u{202E}", "\u{2066}", "\u{2067}", "\u{2068}",
        "\u{2069}",
        "\u{200E}", "\u{200F}", "\u{061C}", "\u{0000}", "\u{001B}", "\u{007F}", "\u{0085}", "\u{009B}",
        "\u{FEFF}",
    ])
    func hiddenCharactersAreDropped(_ hidden: String) {
        #expect(AppText.sanitise("No\(hidden)tes") == "Notes")
    }

    @Test func whitespaceCollapsesAndLengthIsCapped() {
        #expect(AppText.sanitise("  a \n\t b  ") == "a b")
        #expect(
            AppText.sanitise(String(repeating: "x", count: 500)) == String(repeating: "x", count: 40) + "…")
        #expect(AppText.sanitise("\u{202E}\n") == "?")
        #expect(AppText.working(in: "LIVE\u{202E}") == "Working in LIVE")
    }

    // --- signing info ----------------------------------------------------------------------------------------

    @Test func signingLine() {
        #expect(SigningInfo.line(info: ["HCSigningMode": "adhoc"]) == "ad-hoc signed")
        #expect(SigningInfo.line(info: ["HCSigningMode": "self-signed:handcuffs dev"]) == "self-signed")
        #expect(SigningInfo.line(info: ["HCSigningMode": "<script>"]) == "unknown signing")
        #expect(SigningInfo.line(info: [:]) == "unknown signing")
    }

    // --- the app-channel codec against the shared fixtures ----------------------------------------------

    static let fixtures = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
        .appendingPathComponent("../../../protocol/app/fixtures").standardizedFileURL

    static func fixture(_ name: String) throws -> Data {
        try Data(contentsOf: fixtures.appendingPathComponent(name))
    }

    @Test func brainMessagesDecode() throws {
        let line = try Self.fixture("valid/state_working.json").dropLast()
        guard case .state(let state) = try AppChannelCodec.decode(Data(line)) else {
            Issue.record()
            return
        }
        #expect(state.phase == .working && state.mode == .rehearsal && state.app?.name == "Notes")
        #expect(
            try AppChannelCodec.decode(Data(try Self.fixture("valid/ended_stopped.json").dropLast()))
                == .ended(.stopped))
    }

    @Test func appMessagesEncodeToTheFixtureBytes() throws {
        #expect(try AppChannelCodec.encode(.stop) == (try Self.fixture("valid/stop.json")))
        #expect(try AppChannelCodec.encode(.bye) == (try Self.fixture("valid/bye.json")))
        #expect(try AppChannelCodec.encode(.speaking(true)) == (try Self.fixture("valid/speaking_on.json")))
        #expect(try AppChannelCodec.encode(.speaking(false)) == (try Self.fixture("valid/speaking_off.json")))
        #expect(
            try AppChannelCodec.encode(
                .task(id: "tsk_A1b2C3d4E5f6G7h8", text: "Add bread to the list", app: "com.apple.Notes"))
                == (try Self.fixture("valid/task.json")))
    }

    @Test func theTaskEncoderEnforcesTheBrainsLimits() throws {  // security review LOW
        let max = String(repeating: "é", count: 2000)  // 2000 code points, 4000 UTF-8 bytes
        #expect(throws: Never.self) {
            try AppChannelCodec.encode(.task(id: "tsk_A1b2C3d4E5f6G7h8", text: max, app: "com.apple.Notes"))
        }
        for (text, app) in [
            (max + "x", "com.apple.Notes"), ("", "com.apple.Notes"), ("hi", "com.apple.Notes\n"), ("hi", ""),
            (String(repeating: "\u{1F600}", count: 2001), "com.apple.Notes"),
        ] {
            #expect(throws: AppChannelCodec.Invalid.self) {
                try AppChannelCodec.encode(.task(id: "tsk_A1b2C3d4E5f6G7h8", text: text, app: app))
            }
        }
    }

    @Test func invalidBrainLinesAreRefused() throws {
        let names = try FileManager.default.contentsOfDirectory(
            atPath: Self.fixtures.appendingPathComponent("invalid").path)
        #expect(names.count >= 12)
        for name in names {
            let line = Data(try Self.fixture("invalid/\(name)").dropLast())
            #expect(throws: AppChannelCodec.Invalid.self) { try AppChannelCodec.decode(line) }
        }
        for line in [
            #"{"v":1,"type":"state","body":{"seq":1.5,"phase":"ready","mode":"rehearsal","agent":{"id":"agt_cli","name":"cli"},"app":null}}"#,
            #"{"v":1,"type":"ended","body":{"reason":"stopped","live":true}}"#,
            #"{"v":true,"type":"ended","body":{"reason":"quit"}}"#,
        ] {
            #expect(throws: AppChannelCodec.Invalid.self) { try AppChannelCodec.decode(Data(line.utf8)) }
        }
    }
}

/// Source files of app targets, for the scans (comments kept out by a simple line filter).
enum AppSources {
    struct File {
        let path: String
        let code: String
    }

    static let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
        .appendingPathComponent("../../Sources").standardizedFileURL

    static func files(in targets: [String]) throws -> [File] {
        var out: [File] = []
        for target in targets {
            let dir = root.appendingPathComponent(target)
            for name in try FileManager.default.contentsOfDirectory(atPath: dir.path)
            where name.hasSuffix(".swift") {
                let text = try String(contentsOf: dir.appendingPathComponent(name), encoding: .utf8)
                let code = text.split(separator: "\n", omittingEmptySubsequences: false)
                    .filter { !$0.trimmingCharacters(in: .whitespaces).hasPrefix("//") }.joined(
                        separator: "\n")
                out.append(File(path: "\(target)/\(name)", code: code))
            }
        }
        return out
    }
}
