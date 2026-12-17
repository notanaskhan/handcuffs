import Darwin
import Foundation
import HCAccess
import HCAccessTestSupport
import HCInput
import HCReach
import Testing

@testable import HCClient

/// F065 crash record and replay (contract Rev 2 items 4, 5 and 7): F033's hardened store, the strict codec,
/// and the startup replay over fakes.
extension HCClientTests {
    static let writer = HeldInputContents.Writer(pid: 777, startMs: 1_000)
    static let oneEntry =
        "{\"entries\":[{\"bundle_id\":\"com.example.Editor\",\"launch_ms\":\(editorLaunchMs),\"pid\":5151}],"
        + "\"v\":1,\"writer\":{\"pid\":777,\"start_ms\":1000}}"

    @Test func theRecordNameAndBytesAreExact() throws {
        #expect(AXFlagJournal.name(writer: Self.writer) == "ax-flags-777-1000.json")
        #expect(AXFlagJournal.isName("ax-flags-1-1.json"))
        for bad in [
            "ax-flags-1.json", "ax-flags--1.json", "ax-flags-1-1.json.tmp", "held-input-1-1.json",
            "ax-flags-a-1.json",
        ] {
            #expect(!AXFlagJournal.isName(bad), "\(bad)")
        }
        let data = try #require(AXFlagJournal.encode(writer: Self.writer, keys: [editorKey]))
        #expect(String(decoding: data, as: UTF8.self) == Self.oneEntry)
        #expect(AXFlagJournal.decode(data)?.keys == [editorKey])
    }

    @Test(arguments: [
        "{\"entries\":[],\"v\":2,\"writer\":{\"pid\":777,\"start_ms\":1000}}",
        HCClientTests.oneEntry + "x",
        HCClientTests.oneEntry.replacingOccurrences(of: "\"v\":1", with: "\"v\":1,\"v\":1"),
        HCClientTests.oneEntry.replacingOccurrences(of: "com.example.Editor", with: "com example"),
        HCClientTests.oneEntry.replacingOccurrences(of: ",\"v\":1", with: ", \"v\":1"),
        HCClientTests.oneEntry.replacingOccurrences(of: "\"pid\":5151", with: "\"pid\":5151.0"),
    ])
    func aNonCanonicalRecordIsInvalid(_ text: String) {
        #expect(AXFlagJournal.decode(Data(text.utf8)) == nil)
    }

    @Test func fiveEntriesAreInvalid() {
        let keys = (Int32(1)...5).map { LaunchKey(pid: $0, bundleID: "a.b", launchMs: 1) }
        #expect(AXFlagJournal.encode(writer: Self.writer, keys: keys) == nil)
    }

    @Test func theStoreWritesOursAt0600AndRefusesAnUnsafeDirectory() throws {
        let dir = TempDir()
        let journal = AXFlagJournal(store: HeldInputStore(directory: dir.path), writer: Self.writer)
        try journal.write([editorKey])
        var info = stat()
        #expect(stat(dir.file(journal.name), &info) == 0)
        #expect(info.st_mode & 0o7777 == 0o600)
        #expect(dir.names == [journal.name])
        try journal.write([])
        #expect(dir.names.isEmpty)
        chmod(dir.path, 0o755)
        #expect(throws: (any Error).self) { try journal.write([editorKey]) }
    }

    @Test func unsafeFilesAreInvalidAndTheReplayMakesNoCall() throws {
        let cases: [(String, (String) -> Void)] = [
            ("mode 0644", { path in chmod(path, 0o644) }),
            ("two links", { path in _ = link(path, path + ".second") }),
            (
                "fifo",
                { path in
                    unlink(path)
                    _ = mkfifo(path, 0o600)
                }
            ),
            (
                "symlink",
                { path in
                    unlink(path)
                    _ = symlink("/etc/hosts", path)
                }
            ),
            (
                "oversize",
                { path in
                    _ = truncate(path, off_t(AXFlagJournal.maxBytes + 1))
                }
            ),
        ]
        for (name, spoil) in cases {
            let dir = TempDir()
            let store = HeldInputStore(directory: dir.path)
            let dead = HeldInputContents.Writer(pid: 999_999, startMs: 5)
            try AXFlagJournal(store: store, writer: dead).write([editorKey])
            let file = dir.file(AXFlagJournal.name(writer: dead))
            spoil(file)
            let read = store.rawRead(
                AXFlagJournal.name(writer: dead), maxBytes: AXFlagJournal.maxBytes,
                isName: AXFlagJournal.isName)
            if case .data = read { Issue.record("\(name) was readable") }
            let flags = FakeAXFlagBackend()
            let report = AXFlagReplay.run(replayContext(store, flags), enabled: true, privateMode: false)
            #expect(flags.writes.isEmpty, "\(name)")
            #expect(report.released == 0, "\(name)")
        }
    }

    @Test func aDirectoryThatIsNot0700IsNeverRead() throws {
        let dir = TempDir()
        let store = HeldInputStore(directory: dir.path)
        try AXFlagJournal(store: store, writer: HeldInputContents.Writer(pid: 999_999, startMs: 5)).write([
            editorKey
        ])
        chmod(dir.path, 0o755)
        let flags = FakeAXFlagBackend()
        _ = AXFlagReplay.run(replayContext(store, flags), enabled: true, privateMode: false)
        #expect(flags.writes.isEmpty)
    }

    // MARK: - Replay

    func replayContext(
        _ store: HeldInputStore, _ flags: FakeAXFlagBackend, apps: [RunningApp]? = nil,
        fs: FakeBundleFS = FakeBundleFS(),
        start: @escaping @Sendable (Int32) -> ProcessStart = { _ in .noProcess },
        record: @escaping @Sendable (AXFlagReplayReport) -> Void = { _ in }
    ) -> AXFlagReplay.Context {
        let running = Unchecked(
            value: apps ?? [
                RunningApp(
                    pid: editorPID, bundleID: editorID, name: "E", launchDate: editorLaunch,
                    bundlePath: editorPath)
            ])
        return AXFlagReplay.Context(
            store: store, processStart: start, appFacts: { pid in running.value.first { $0.pid == pid } },
            fs: fs,
            backend: flags, own: OwnApps(pids: [], bundleIDs: []), log: { _ in }, record: record)
    }

    func seeded(_ dir: TempDir, writer: HeldInputContents.Writer = .init(pid: 999_999, startMs: 5)) throws
        -> HeldInputStore
    {
        let store = HeldInputStore(directory: dir.path)
        try AXFlagJournal(store: store, writer: writer).write([editorKey])
        return store
    }

    @Test func replaySendsOneFalseForTheSameLaunchAndDeletesTheFile() throws {
        let dir = TempDir()
        let flags = FakeAXFlagBackend()
        let report = AXFlagReplay.run(
            replayContext(try seeded(dir), flags), enabled: true, privateMode: false)
        #expect(flags.writes == [.init(pid: editorPID, on: false)])
        #expect(report.released == 1)
        #expect(dir.names.isEmpty)
    }

    @Test func replaySkipsAReusedPidANonElectronAppAndAGoneApp() throws {
        let variants: [[RunningApp]] = [
            [
                RunningApp(
                    pid: editorPID, bundleID: editorID, name: "E", launchDate: editorLaunch + 0.002,
                    bundlePath: editorPath)
            ],
            [
                RunningApp(
                    pid: editorPID, bundleID: "com.example.Other", name: "E", launchDate: editorLaunch,
                    bundlePath: editorPath)
            ],
            [
                RunningApp(
                    pid: editorPID, bundleID: editorID, name: "E", launchDate: editorLaunch,
                    bundlePath: "/Applications/Plain.app")
            ],
            [],
        ]
        for apps in variants {
            let dir = TempDir()
            let flags = FakeAXFlagBackend()
            let report = AXFlagReplay.run(
                replayContext(try seeded(dir), flags, apps: apps), enabled: true, privateMode: false)
            #expect(flags.writes.isEmpty)
            #expect(report.skipped == 1)
            #expect(dir.names.isEmpty)
        }
    }

    @Test func replayOffPrivateOrUntrustedTouchesNothing() throws {
        for (enabled, privateMode, trusted) in [
            (false, false, true), (true, true, true), (true, false, false),
        ] {
            let dir = TempDir()
            let store = try seeded(dir)
            let name = try #require(dir.names.first)
            let before = try Data(contentsOf: URL(fileURLWithPath: dir.file(name)))
            let flags = FakeAXFlagBackend(trusted: trusted)
            let report = AXFlagReplay.run(
                replayContext(store, flags), enabled: enabled, privateMode: privateMode)
            #expect(flags.writes.isEmpty)
            #expect(report.leftAlone == 1)
            #expect(try Data(contentsOf: URL(fileURLWithPath: dir.file(name))) == before)
            if !enabled { #expect(flags.trusts == 0) }
        }
    }

    @Test func aRunningWritersFileIsLeftUnread() throws {
        let dir = TempDir()
        let flags = FakeAXFlagBackend()
        let store = try seeded(dir, writer: .init(pid: 4321, startMs: 77))
        let report = AXFlagReplay.run(
            replayContext(store, flags, start: { $0 == 4321 ? .started(77) : .noProcess }), enabled: true,
            privateMode: false)
        #expect(report.leftAlive == 1)
        #expect(flags.writes.isEmpty)
        #expect(dir.names.count == 1)
    }

    /// F064 security review d: a writer whose start can't be read may still run; its file is left alone.
    @Test func aWriterWithAnUnknownStartIsLeftUnread() throws {
        let dir = TempDir()
        let flags = FakeAXFlagBackend()
        let store = try seeded(dir, writer: .init(pid: 4321, startMs: 77))
        let report = AXFlagReplay.run(
            replayContext(store, flags, start: { $0 == 4321 ? .unknown : .noProcess }), enabled: true,
            privateMode: false)
        #expect(report.leftAlive == 1)
        #expect(flags.writes.isEmpty)
        #expect(dir.names.count == 1)
    }

    @Test func aFailedFalseIsWrittenBackAndAtMostEightFilesAreRead() throws {
        let dir = TempDir()
        let flags = FakeAXFlagBackend()
        flags.script(pid: editorPID, on: false, [.failed(-25_200)])
        let store = try seeded(dir)
        _ = AXFlagReplay.run(replayContext(store, flags), enabled: true, privateMode: false)
        #expect(dir.names.count == 1)

        let many = TempDir()
        let manyStore = HeldInputStore(directory: many.path)
        for pid in Int32(1)...10 {
            try AXFlagJournal(store: manyStore, writer: .init(pid: 900_000 + pid, startMs: 1)).write([
                editorKey
            ])
        }
        let report = AXFlagReplay.run(
            replayContext(manyStore, FakeAXFlagBackend()), enabled: true, privateMode: false)
        #expect(report.leftForLater == 2)
        #expect(many.names.count == 2)
    }

    @Test func theReplayCountsGoToTheEventLog() throws {
        let line = ClientEventLog.flagsLine(
            {
                var report = AXFlagReplayReport()
                report.released = 2
                report.skipped = 1
                return report
            }(), tsNs: 9)
        #expect(
            line
                == "{\"event\":\"ax_flag_replay\",\"failed\":0,\"released\":2,\"skipped\":1,\"ts_ns\":9,\"v\":1}\n"
        )
    }
}
