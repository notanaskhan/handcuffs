import Darwin
import Foundation
import HCAudio
import HCReach

/// The client's event log (F033, ADR 0011): `$HOME/Library/Logs/handcuffs/client-events.jsonl`, next to
/// the brain's timing logs. One JSON line per release replay, counts only (no pids, keycodes or bundle
/// ids). Nothing is written unless a replay had something to report.
///
/// - The directory is created 0700 if missing, then opened `O_NOFOLLOW` and must be ours.
/// - Capped: a file over `maxBytes` is renamed to `client-events.1.jsonl` (replacing it) before the append,
///   so the log never passes about twice `maxBytes`.
/// - The line is appended with one `write` on an `O_APPEND | O_NOFOLLOW` descriptor, mode 0600.
/// - Any failure drops the record silently: the log never blocks or fails a replay.
public struct ClientEventLog: Sendable {
    public static let fileName = "client-events.jsonl"
    public static let rotatedName = "client-events.1.jsonl"
    public static let maxBytes: Int64 = 1024 * 1024

    public let directory: String

    public init(directory: String) {
        self.directory = directory
    }

    /// `$HOME/Library/Logs/handcuffs` (HOME from the environment the brain passes, else the account's).
    public static func defaultDirectory(environment: [String: String]) -> String {
        let home = environment["HOME"].flatMap { $0.isEmpty ? nil : $0 } ?? NSHomeDirectory()
        return home + "/Library/Logs/handcuffs"
    }

    /// The exact record for one replay.
    public static func line(_ report: ReplayReport, tsNs: Int64) -> String {
        let event = report.leftByFlag > 0 && report.replayed == 0 ? "release_replay_off" : "release_replay"
        return "{\"event\":\"\(event)\",\"failed\":\(report.failed),\"rejected\":\(report.rejected > 0),"
            + "\"released\":\(report.released),\"skipped\":\(report.skipped),\"ts_ns\":\(tsNs),\"v\":1}\n"
    }

    public func record(_ report: ReplayReport) {
        let tsNs = Int64(clamping: DispatchTime.now().uptimeNanoseconds)
        append(Self.line(report, tsNs: tsNs))
    }

    /// F065: the record for one AX flag replay, counts only.
    public static func flagsLine(_ report: AXFlagReplayReport, tsNs: Int64) -> String {
        "{\"event\":\"ax_flag_replay\",\"failed\":\(report.failed),\"released\":\(report.released),"
            + "\"skipped\":\(report.skipped),\"ts_ns\":\(tsNs),\"v\":1}\n"
    }

    public func recordFlags(_ report: AXFlagReplayReport) {
        append(Self.flagsLine(report, tsNs: Int64(clamping: DispatchTime.now().uptimeNanoseconds)))
    }

    /// F179 (d): one pre-act reach check, the outcome code and its time only (no pid, bundle id or bounds).
    /// The code is one of a fixed set (`PreActReach.Outcome.code`); anything else is written as `other`.
    public static func preActLine(code: String, us: Int64, tsNs: Int64) -> String {
        let known: Set<String> = [
            "ok", "no_pid", "unverified", "pid_reused", "not_trusted", "minimized", "fullscreen", "off_space",
            "off_stage", "not_running",
        ]
        let safe = known.contains(code) ? code : "other"
        return
            "{\"code\":\"\(safe)\",\"event\":\"pre_act_reach\",\"ts_ns\":\(tsNs),\"us\":\(max(us, 0)),\"v\":1}\n"
    }

    public func recordPreAct(code: String, us: Int64) {
        append(
            Self.preActLine(code: code, us: us, tsNs: Int64(clamping: DispatchTime.now().uptimeNanoseconds)))
    }

    /// fix-f053-activation D5: one bring step: closed codes and numbers only (no pid, bundle id or name).
    public static func bringLine(_ report: BringForwardReport, tsNs: Int64) -> String {
        let span = report.span
        let reads = span.reads
        func num(_ value: Int64?) -> String { value.map(String.init) ?? "null" }
        func text(_ value: String?) -> String { value.map { "\"\($0)\"" } ?? "null" }
        let fields: [(String, String)] = [
            ("activate_us", num(span.activateUs)), ("event", "\"bring_forward\""),
            ("home_no", "\(reads.homeNo)"), ("home_unknown", "\(reads.homeUnknown)"),
            ("home_yes", "\(reads.homeYes)"), ("in_place", "\(span.inPlace)"),
            ("outcome", text(report.outcome.code)),
            ("polls", "\(reads.polls)"),
            ("reach_us", num(span.reachUs)),
            ("repairs", "[" + span.repairs.map { "\"\($0.rawValue)\"" }.joined(separator: ",") + "]"),
            ("restore", text(span.restore?.rawValue)),
            ("return_us", num(span.returnUs)), ("rung", text(span.rung?.rawValue)),
            ("stage_extended", "\(span.stageExtended)"), ("target_front_us", num(span.targetFrontUs)),
            ("target_no", "\(reads.targetNo)"), ("target_unknown", "\(reads.targetUnknown)"),
            ("target_yes", "\(reads.targetYes)"), ("total_us", "\(span.totalUs)"), ("ts_ns", "\(tsNs)"),
            ("v", "1"), ("wide_home", "\(reads.wideHome)"), ("wide_other", "\(reads.wideOther)"),
            ("wide_target", "\(reads.wideTarget)"), ("wide_unknown", "\(reads.wideUnknown)"),
        ]
        return "{" + fields.map { "\"\($0.0)\":\($0.1)" }.joined(separator: ",") + "}\n"
    }

    public func recordBring(_ report: BringForwardReport) {
        append(Self.bringLine(report, tsNs: Int64(clamping: DispatchTime.now().uptimeNanoseconds)))
    }

    /// 2026-12-26: the on-device recognizer's hint counts per source (never a word).
    public static func speechHintsLine(_ counts: SpeechHints.Counts, tsNs: Int64) -> String {
        "{\"apps\":\(counts.apps),\"event\":\"speech_hints\",\"labels\":\(counts.labels),"
            + "\"names\":\(counts.names),\"total\":\(counts.total),\"ts_ns\":\(tsNs),\"v\":1}\n"
    }

    public func recordSpeechHints(_ counts: SpeechHints.Counts) {
        append(Self.speechHintsLine(counts, tsNs: Int64(clamping: DispatchTime.now().uptimeNanoseconds)))
    }

    /// 2026-12-26: which recognizer locale is used, where it came from and whether its region is the user's.
    /// Closed values only (`SpeechLocale.logID`: a short system locale id, else "other"/"none").
    public static func speechLocaleLine(_ probe: SpeechProbe, region: String?, tsNs: Int64) -> String {
        let source = probe.transcriberLocaleSource?.rawValue ?? "none"
        let matches = SpeechLocale.regionMatches(probe.transcriberLocale, region: region)
        return "{\"assets\":\"\(probe.transcriberAssets.rawValue)\",\"dictation\":"
            + "\"\(SpeechLocale.logID(probe.dictationLocale))\",\"event\":\"speech_locale\","
            + "\"locale\":\"\(SpeechLocale.logID(probe.transcriberLocale))\",\"region_match\":\(matches),"
            + "\"source\":\"\(source)\",\"ts_ns\":\(tsNs),\"v\":1}\n"
    }

    public func recordSpeechLocale(_ probe: SpeechProbe) {
        append(
            Self.speechLocaleLine(
                probe, region: Locale.current.region?.identifier,
                tsNs: Int64(clamping: DispatchTime.now().uptimeNanoseconds)))
    }

    func append(_ line: String) {
        try? FileManager.default.createDirectory(
            atPath: directory, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        let dirFD = open(directory, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC)
        guard dirFD >= 0 else { return }
        defer { close(dirFD) }
        var dirInfo = stat()
        guard fstat(dirFD, &dirInfo) == 0, dirInfo.st_uid == getuid() else { return }
        var info = stat()
        if fstatat(dirFD, Self.fileName, &info, AT_SYMLINK_NOFOLLOW) == 0, Int64(info.st_size) > Self.maxBytes
        {
            renameat(dirFD, Self.fileName, dirFD, Self.rotatedName)
        }
        let fd = openat(dirFD, Self.fileName, O_WRONLY | O_APPEND | O_CREAT | O_NOFOLLOW | O_CLOEXEC, 0o600)
        guard fd >= 0 else { return }
        defer { close(fd) }
        var fileInfo = stat()
        guard fstat(fd, &fileInfo) == 0, fileInfo.st_mode & S_IFMT == S_IFREG, fileInfo.st_uid == getuid()
        else { return }
        let bytes = Array(line.utf8)
        _ = bytes.withUnsafeBytes { Darwin.write(fd, $0.baseAddress, $0.count) }
    }
}
