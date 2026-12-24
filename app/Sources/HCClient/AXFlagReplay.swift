import Foundation
import HCAccess
import HCInput
import HCReach

/// What one AX flag replay did (counts only).
public struct AXFlagReplayReport: Equatable, Sendable {
    public var released = 0
    public var skipped = 0
    public var failed = 0
    /// Files deleted as invalid (bad name/writer match, bad content, unsafe file).
    public var rejected = 0
    /// Files of running writers, left unread.
    public var leftAlive = 0
    /// Files left in place by `--no-release-replay`, Private mode or a missing Accessibility grant.
    public var leftAlone = 0
    /// Files of dead writers past `maxFiles`, left for a later start.
    public var leftForLater = 0

    public init() {}

    public var isEmpty: Bool { self == AXFlagReplayReport() }
}

/// Sends the balancing `false` for app flag writes an earlier client couldn't undo (F065, ADR 0017; ADR 0082:
/// each entry's own flag). Runs once at client start, right after `CrashReplay.run`, before the bridge connects.
///
/// For every `ax-flags-<pid>-<start ms>.json` in the run dir (`HeldInputStore`'s hardened raw I/O):
/// - its writer still runs (that pid's start time equals the name's) → left unread, takes no slot;
/// - at most `maxFiles` dead writers' files per start; the rest wait;
/// - unreadable, not canonical, or its writer doesn't match its name → deleted, no AX call;
/// - each entry gets one `false` only when its pid now runs with the same bundle id (byte for byte) and the
///   same launch ms, is still an Electron bundle (a Chromium browser for Chromium's flag) and isn't ours;
///   anything else is dropped with no call;
/// - entries whose `false` definitely failed are written back under the same name; else the file goes.
/// Off (`HC_NO_RELEASE_REPLAY=1`), in Private mode, or without Accessibility: nothing is read, written,
/// removed or sent.
public enum AXFlagReplay {
    public static let maxFiles = 8

    public struct Context: Sendable {
        public var store: HeldInputStore
        /// F064 (security review d): three-way, `ProcessFacts.processStart(pid:)` in the client.
        public var processStart: @Sendable (Int32) -> ProcessStart
        public var appFacts: @Sendable (Int32) -> RunningApp?
        public var fs: any BundleFS
        public var backend: any AXFlagBackend
        public var own: OwnApps
        public var log: @Sendable (String) -> Void
        public var record: @Sendable (AXFlagReplayReport) -> Void
        /// Security pass MEDIUM: VoiceOver is on: Chromium's flag is left on (dropped with no call).
        public var assistiveOn: @Sendable () -> Bool = { false }

        public init(
            store: HeldInputStore, processStart: @escaping @Sendable (Int32) -> ProcessStart,
            appFacts: @escaping @Sendable (Int32) -> RunningApp?, fs: any BundleFS,
            backend: any AXFlagBackend,
            own: OwnApps, log: @escaping @Sendable (String) -> Void,
            record: @escaping @Sendable (AXFlagReplayReport) -> Void
        ) {
            self.store = store
            self.processStart = processStart
            self.appFacts = appFacts
            self.fs = fs
            self.backend = backend
            self.own = own
            self.log = log
            self.record = record
        }
    }

    @discardableResult
    public static func run(
        _ context: Context, enabled: Bool, privateMode: Bool, assistiveOn: (@Sendable () -> Bool)? = nil
    ) -> AXFlagReplayReport {
        var context = context
        if let assistiveOn { context.assistiveOn = assistiveOn }
        var report = AXFlagReplayReport()
        guard enabled, !privateMode, context.backend.isTrusted() else {
            report.leftAlone = context.store.rawNames(matching: AXFlagJournal.isName).count
            finish(report, context)
            return report
        }
        var slots = maxFiles
        for name in context.store.rawNames(matching: AXFlagJournal.isName) {
            if let writer = AXFlagJournal.writer(fromName: name),
                CrashReplay.mayRun(context.processStart(writer.pid), started: writer.startMs)
            {
                report.leftAlive += 1
                continue
            }
            guard slots > 0 else {
                report.leftForLater += 1
                continue
            }
            slots -= 1
            replay(name, context, &report)
        }
        finish(report, context)
        return report
    }

    private static func replay(_ name: String, _ context: Context, _ report: inout AXFlagReplayReport) {
        let read = context.store.rawRead(name, maxBytes: AXFlagJournal.maxBytes, isName: AXFlagJournal.isName)
        if read == .missing { return }
        guard case .data(let data) = read, let decoded = AXFlagJournal.decode(data),
            decoded.writer == AXFlagJournal.writer(fromName: name)
        else {
            report.rejected += 1
            try? context.store.rawDelete(name, isName: AXFlagJournal.isName)
            return
        }
        var kept: [LaunchKey] = []
        for key in decoded.keys {
            let assistive = key.flag == .enhancedUserInterface && context.assistiveOn()
            guard !assistive, isSameFlaggedLaunch(key, context) else {
                report.skipped += 1
                continue
            }
            switch context.backend.set(key.flag, pid: key.pid, on: false) {
            case .ok, .maybeApplied, .unsupported: report.released += 1
            case .untrusted, .failed:
                report.failed += 1
                kept.append(key)
            }
        }
        let journal = AXFlagJournal(store: context.store, writer: decoded.writer)
        try? journal.write(kept)
    }

    /// The same launch, not ours, and still the kind of app its flag is for (an Electron bundle; ADR 0082: a
    /// Chromium-family browser, `ChromiumHints`).
    private static func isSameFlaggedLaunch(_ key: LaunchKey, _ context: Context) -> Bool {
        guard let facts = context.appFacts(key.pid), facts.pid == key.pid else { return false }
        let identity = AppIdentity(
            bundle: facts.bundleID, launchMs: facts.launchDate.map(ProcessFacts.millis))
        guard key.matches(identity), !context.own.contains(pid: key.pid, bundleID: key.bundleID) else {
            return false
        }
        switch key.flag {
        case .manualAccessibility:
            return ElectronDetect.isElectron(bundlePath: facts.bundlePath, fs: context.fs)
        case .enhancedUserInterface: return ChromiumHints.isChromium(key.bundleID)
        }
    }

    private static func finish(_ report: AXFlagReplayReport, _ context: Context) {
        guard !report.isEmpty else { return }
        context.log(
            "hc-client: accessibility flag replay: \(report.released) released, \(report.skipped) skipped, "
                + "\(report.failed) failed")
        context.record(report)
    }
}
