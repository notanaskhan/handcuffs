import Foundation
import HCAccess
import HCAccessTestSupport
import HCReach
import HCStop
import Testing

@testable import HCClient

/// ADR 0082: Chromium's `AXEnhancedUserInterface` lease on the computer-use path, on three Chromium browsers.
final class WebFlagRig: @unchecked Sendable {
    static let pid: Int32 = 6161
    static let launch = Date(timeIntervalSince1970: 1_700_000_100)
    let flags = FakeAXFlagBackend()
    let clock = ManualNow()
    let dir = TempDir()
    let latch = StopLatch()
    let journal: AXFlagJournal
    let lease: AXFlagLease
    let bundle: String
    var trees: [CuWebFlag.Tree] = []
    var slept = 0
    var privateMode = false
    let voiceOver = Flag()

    init(bundle: String) {
        self.bundle = bundle
        journal = AXFlagJournal(
            store: HeldInputStore(directory: dir.path),
            writer: HeldInputContents.Writer(pid: 778, startMs: 1_000))
        let launchMs = ProcessFacts.millis(Self.launch)
        let latch = latch
        let identity: @Sendable (Int32) -> AppIdentity? = { pid in
            pid == Self.pid ? AppIdentity(bundle: bundle, launchMs: launchMs) : nil
        }
        lease = AXFlagLease(
            backend: flags, records: journal, identity: identity, now: clock.now,
            isStopped: { latch.isStopped }, assistiveOn: { [voiceOver] in voiceOver.on })
    }

    var key: LaunchKey {
        LaunchKey(
            pid: Self.pid, bundleID: bundle, launchMs: ProcessFacts.millis(Self.launch),
            flag: .enhancedUserInterface)
    }

    func web(newSetsOff: Bool = false) -> CuWebFlag {
        let bundle = bundle
        return CuWebFlag(
            lease: lease, backend: flags,
            appFacts: { pid in
                pid == Self.pid
                    ? RunningApp(pid: pid, bundleID: bundle, name: "B", launchDate: Self.launch) : nil
            }, own: OwnApps(pids: [], bundleIDs: []),
            tree: { [self] _ in trees.isEmpty ? CuWebFlag.Tree(hasPage: false, count: 3) : trees.removeFirst()
            },
            sleepMs: { [self] in slept += $0 }, privateMode: { [self] in privateMode }, newSetsOff: newSetsOff
        )
    }

    var recorded: [LaunchKey] {
        guard
            case .data(let data) = journal.store.rawRead(
                journal.name, maxBytes: AXFlagJournal.maxBytes, isName: AXFlagJournal.isName),
            let decoded = AXFlagJournal.decode(data)
        else { return [] }
        return decoded.keys
    }
}

struct CuWebFlagTests {
    static let browsers = ["com.google.Chrome", "com.microsoft.edgemac", "com.brave.Browser.beta"]

    @Test(arguments: browsers)
    func aChromiumBrowserGetsTheFlagRecordedFirstAndTheFirstReadWaitsForThePage(_ bundle: String) {
        let rig = WebFlagRig(bundle: bundle)
        rig.trees = [
            .init(hasPage: false, count: 5), .init(hasPage: true, count: 40), .init(hasPage: true, count: 90),
            .init(hasPage: true, count: 90),
        ]
        let web = rig.web()
        #expect(web.prepare(agent: "agt_cli", pid: WebFlagRig.pid) == .settled(waitedMs: 300))
        #expect(rig.flags.writes == [.init(pid: WebFlagRig.pid, on: true, flag: .enhancedUserInterface)])
        #expect(rig.recorded == [rig.key])
        // the next read only refreshes the lease: no write, no wait
        #expect(web.prepare(agent: "agt_cli", pid: WebFlagRig.pid) == .held)
        #expect(rig.flags.trues() == 1 && rig.slept == 300)
        // every stop and exit restores it, and the record goes
        rig.lease.releaseAll(.doubleEsc)
        #expect(rig.flags.writes.last == .init(pid: WebFlagRig.pid, on: false, flag: .enhancedUserInterface))
        #expect(rig.flags.balanced && rig.recorded.isEmpty)
    }

    @Test(arguments: browsers)
    func aPageThatNeverAppearsWaitsAtMostThreeSeconds(_ bundle: String) {
        let rig = WebFlagRig(bundle: bundle)
        #expect(
            rig.web().prepare(agent: "agt_cli", pid: WebFlagRig.pid) == .settled(waitedMs: CuWebFlag.settleMs)
        )
    }

    @Test(arguments: browsers)
    func aFlagVoiceOverTurnedOnIsNeverOurs(_ bundle: String) {
        let rig = WebFlagRig(bundle: bundle)
        rig.flags.preset(pid: WebFlagRig.pid, .enhancedUserInterface)
        let web = rig.web()
        #expect(web.prepare(agent: "agt_cli", pid: WebFlagRig.pid) == .refused)
        #expect(web.prepare(agent: "agt_cli", pid: WebFlagRig.pid) == .refused)
        rig.lease.releaseAll(.doubleEsc)
        #expect(rig.flags.writes.isEmpty && rig.recorded.isEmpty)
    }

    @Test(arguments: browsers)
    func anErrorThatStillTurnedTheFlagOnIsHeldAndRestored(_ bundle: String) {
        let rig = WebFlagRig(bundle: bundle)
        rig.flags.script(pid: WebFlagRig.pid, on: true, flag: .enhancedUserInterface, [.failed(-25200)])
        rig.flags.appliesDespiteErrors(pid: WebFlagRig.pid, .enhancedUserInterface)
        rig.trees = [.init(hasPage: true, count: 9), .init(hasPage: true, count: 9)]
        #expect(rig.web().prepare(agent: "agt_cli", pid: WebFlagRig.pid) == .settled(waitedMs: 100))
        rig.lease.observed(agent: "agt_cli", bundleID: "com.example.Other")  // the agent left the browser
        #expect(rig.flags.falses(WebFlagRig.pid) == 1 && rig.flags.balanced)
    }

    @Test(arguments: browsers)
    func anErrorThatDidNotTurnItOnIsFinalAndUnrecorded(_ bundle: String) {
        let rig = WebFlagRig(bundle: bundle)
        rig.flags.script(pid: WebFlagRig.pid, on: true, flag: .enhancedUserInterface, [.failed(-25200)])
        let web = rig.web()
        #expect(web.prepare(agent: "agt_cli", pid: WebFlagRig.pid) == .refused)
        #expect(web.prepare(agent: "agt_cli", pid: WebFlagRig.pid) == .refused)
        #expect(rig.flags.trues() == 1 && rig.recorded.isEmpty)
    }

    @Test(arguments: browsers)
    func thirtySecondsWithoutAReadRestoresIt(_ bundle: String) {
        let rig = WebFlagRig(bundle: bundle)
        rig.trees = [.init(hasPage: true, count: 1), .init(hasPage: true, count: 1)]
        _ = rig.web().prepare(agent: "agt_cli", pid: WebFlagRig.pid)
        rig.clock.advance(31)
        rig.lease.tick()
        #expect(rig.flags.falses(WebFlagRig.pid) == 1 && rig.flags.balanced && rig.recorded.isEmpty)
    }

    @Test func nothingIsWrittenInPrivateModeWithTheOffSwitchUntrustedOrForOtherApps() {
        let rig = WebFlagRig(bundle: "com.google.Chrome")
        rig.privateMode = true
        #expect(rig.web().prepare(agent: "agt_cli", pid: WebFlagRig.pid) == .refused)
        rig.privateMode = false
        #expect(rig.web(newSetsOff: true).prepare(agent: "agt_cli", pid: WebFlagRig.pid) == .refused)
        rig.flags.trusted = false
        #expect(rig.web().prepare(agent: "agt_cli", pid: WebFlagRig.pid) == .refused)
        #expect(rig.web().prepare(agent: "agt_cli", pid: 1) == .notChromium)
        for native in ["com.apple.Safari", "org.mozilla.firefox", "com.apple.mail"] {
            #expect(
                WebFlagRig(bundle: native).web().prepare(agent: "agt_cli", pid: WebFlagRig.pid)
                    == .notChromium)
        }
        #expect(rig.flags.writes.isEmpty)
    }
}

extension HCClientTests {
    @Test func theJournalKeepsEachEntrysFlagAndReadsOldRecords() throws {
        let writer = HeldInputContents.Writer(pid: 9, startMs: 1)
        let chrome = LaunchKey(
            pid: 4, bundleID: "com.google.Chrome", launchMs: 7, flag: .enhancedUserInterface)
        let data = try #require(AXFlagJournal.encode(writer: writer, keys: [chrome, editorKey]))
        #expect(String(decoding: data, as: UTF8.self).contains("\"flag\":\"enhanced\""))
        #expect(AXFlagJournal.decode(data)?.keys.sorted() == [chrome, editorKey].sorted())
        let old = Data(
            ("{\"entries\":[{\"bundle_id\":\"com.example.Editor\",\"launch_ms\":7,\"pid\":4}],\"v\":1,"
                + "\"writer\":{\"pid\":9,\"start_ms\":1}}").utf8)
        #expect(AXFlagJournal.decode(old)?.keys.first?.flag == .manualAccessibility)
        for bad in ["manual", "other", ""] {
            let text =
                "{\"entries\":[{\"bundle_id\":\"com.example.Editor\",\"flag\":\"\(bad)\",\"launch_ms\":7,"
                + "\"pid\":4}],\"v\":1,\"writer\":{\"pid\":9,\"start_ms\":1}}"
            #expect(AXFlagJournal.decode(Data(text.utf8)) == nil, "\(bad)")
        }
    }

    @Test func aCrashedClientsChromiumFlagIsRestoredOnTheNextStart() throws {
        let dir = TempDir()
        let store = HeldInputStore(directory: dir.path)
        let launch = Date(timeIntervalSince1970: 1_700_000_200)
        let chrome = LaunchKey(
            pid: 4343, bundleID: "com.google.Chrome", launchMs: ProcessFacts.millis(launch),
            flag: .enhancedUserInterface)
        try AXFlagJournal(store: store, writer: .init(pid: 999_999, startMs: 5)).write([chrome, editorKey])
        let flags = FakeAXFlagBackend()
        let apps = [
            RunningApp(pid: 4343, bundleID: "com.google.Chrome", name: "C", launchDate: launch),
            RunningApp(
                pid: editorPID, bundleID: editorID, name: "E", launchDate: editorLaunch,
                bundlePath: editorPath),
        ]
        let report = AXFlagReplay.run(
            replayContext(store, flags, apps: apps), enabled: true, privateMode: false)
        #expect(report.released == 2)
        #expect(
            Set(flags.writes)
                == [
                    .init(pid: 4343, on: false, flag: .enhancedUserInterface),
                    .init(pid: editorPID, on: false, flag: .manualAccessibility),
                ])
        #expect(dir.names.isEmpty)
        // a pid now running something that is not a Chromium browser gets no call
        let other = TempDir()
        let store2 = HeldInputStore(directory: other.path)
        try AXFlagJournal(store: store2, writer: .init(pid: 999_999, startMs: 5)).write([chrome])
        let flags2 = FakeAXFlagBackend()
        let swapped = [
            RunningApp(pid: 4343, bundleID: "com.google.Chrome", name: "C", launchDate: editorLaunch)
        ]
        _ = AXFlagReplay.run(replayContext(store2, flags2, apps: swapped), enabled: true, privateMode: false)
        #expect(flags2.writes.isEmpty)
    }

    /// Security pass MEDIUM: VoiceOver turned on while we held the flag: it needs the flag too, so our
    /// release and the crash replay never turn it off.
    @Test func voiceOverKeepsTheFlagOnAtReleaseAndAtReplay() throws {
        let rig = WebFlagRig(bundle: "com.google.Chrome")
        rig.trees = [.init(hasPage: true, count: 1), .init(hasPage: true, count: 1)]
        _ = rig.web().prepare(agent: "agt_cli", pid: WebFlagRig.pid)
        rig.voiceOver.on = true
        rig.lease.releaseAll(.doubleEsc)
        #expect(rig.flags.falses() == 0 && rig.recorded.isEmpty)
        let dir = TempDir()
        let store = HeldInputStore(directory: dir.path)
        let launch = Date(timeIntervalSince1970: 1_700_000_200)
        let chrome = LaunchKey(
            pid: 4343, bundleID: "com.google.Chrome", launchMs: ProcessFacts.millis(launch),
            flag: .enhancedUserInterface)
        try AXFlagJournal(store: store, writer: .init(pid: 999_999, startMs: 5)).write([chrome, editorKey])
        let flags = FakeAXFlagBackend()
        let apps = [
            RunningApp(pid: 4343, bundleID: "com.google.Chrome", name: "C", launchDate: launch),
            RunningApp(
                pid: editorPID, bundleID: editorID, name: "E", launchDate: editorLaunch,
                bundlePath: editorPath),
        ]
        _ = AXFlagReplay.run(
            replayContext(store, flags, apps: apps), enabled: true, privateMode: false, assistiveOn: { true })
        // Electron's flag is still released
        #expect(flags.writes == [.init(pid: editorPID, on: false, flag: .manualAccessibility)])
        #expect(dir.names.isEmpty)
    }
}

final class Flag: @unchecked Sendable {
    private let lock = NSLock()
    private var value = false
    var on: Bool {
        get { lock.withLock { value } }
        set { lock.withLock { value = newValue } }
    }
}

/// v1.29: an Electron app gets Electron's own flag on every map read (its page has no tree without it); a
/// Chromium browser only for the reads that ask for it; any other app none.
struct CuWebFlagElectronTests {
    static let path = "/Applications/Notes Like.app"

    func web(_ rig: WebFlagRig, bundlePath: String?) -> CuWebFlag {
        let bundle = rig.bundle
        return CuWebFlag(
            lease: rig.lease, backend: rig.flags,
            appFacts: { pid in
                pid == WebFlagRig.pid
                    ? RunningApp(
                        pid: pid, bundleID: bundle, name: "E", launchDate: WebFlagRig.launch,
                        bundlePath: bundlePath) : nil
            }, own: OwnApps(pids: [], bundleIDs: []),
            tree: { _ in CuWebFlag.Tree(hasPage: true, count: 20) }, sleepMs: { _ in },
            privateMode: { false }, fs: FakeBundleFS(electron: [Self.path]))
    }

    @Test func anElectronAppLeasesManualAccessibilityOnEveryRead() {
        let rig = WebFlagRig(bundle: "com.example.noteslike")
        let flag = web(rig, bundlePath: Self.path)
        #expect(
            flag.prepare(agent: "agt_cli", pid: WebFlagRig.pid, chromium: false) == .settled(waitedMs: 100))
        #expect(rig.flags.writes == [.init(pid: WebFlagRig.pid, on: true, flag: .manualAccessibility)])
        #expect(flag.prepare(agent: "agt_cli", pid: WebFlagRig.pid, chromium: false) == .held)
        rig.lease.releaseAll(.doubleEsc)
        #expect(rig.flags.balanced)
    }

    @Test func anExcludedElectronAppNeverGetsTheFlag() {
        let rig = WebFlagRig(bundle: "com.bitwarden.desktop")
        #expect(
            web(rig, bundlePath: Self.path).prepare(agent: "agt_cli", pid: WebFlagRig.pid, chromium: false)
                == .refused)
        #expect(rig.flags.writes.isEmpty)
    }

    @Test func aNativeAppAndABrowserWithoutPassCGetNoFlag() {
        let rig = WebFlagRig(bundle: "com.example.native")
        #expect(
            web(rig, bundlePath: "/Applications/Plain.app").prepare(
                agent: "agt_cli", pid: WebFlagRig.pid, chromium: false) == .notChromium)
        let browser = WebFlagRig(bundle: "com.google.Chrome")
        #expect(
            web(browser, bundlePath: nil).prepare(
                agent: "agt_cli", pid: WebFlagRig.pid, chromium: false) == .notChromium)
        #expect(rig.flags.writes.isEmpty && browser.flags.writes.isEmpty)
    }
}
