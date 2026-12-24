import Foundation
import HCAccess

/// One app launch: the pid, its bundle id and its launch time in whole ms (`ProcessFacts.millis`).
/// ADR 0082: and which app flag it holds (Electron's, or Chromium's `enhancedUserInterface`).
public struct LaunchKey: Hashable, Sendable, Comparable {
    public var pid: Int32
    public var bundleID: String
    public var launchMs: Int64
    public var flag: AXAppFlag

    public init(pid: Int32, bundleID: String, launchMs: Int64, flag: AXAppFlag = .manualAccessibility) {
        self.pid = pid
        self.bundleID = bundleID
        self.launchMs = launchMs
        self.flag = flag
    }

    public static func < (lhs: LaunchKey, rhs: LaunchKey) -> Bool {
        (lhs.pid, lhs.launchMs, lhs.bundleID, lhs.flag) < (rhs.pid, rhs.launchMs, rhs.bundleID, rhs.flag)
    }

    /// Whether `identity` is this launch: same bundle id byte for byte and exactly the same launch ms.
    public func matches(_ identity: AppIdentity?) -> Bool {
        guard let identity, let bundle = identity.bundle, let launch = identity.launchMs else { return false }
        return PrivateLatch.same(bundle, bundleID) && launch == launchMs
    }
}

/// Where a lease records the apps it set `AXManualAccessibility` on (F065, ADR 0017). Written before each
/// `true`, so a crash or SIGKILL leaves a record the next client start replays as a `false`.
public protocol AXFlagRecords: Sendable {
    /// Replaces the record with exactly `keys` (none → the file is removed).
    func write(_ keys: [LaunchKey]) throws
}

/// The crash record: `ax-flags-<pid>-<start ms>.json` in the run dir, through `HeldInputStore`'s hardened
/// raw I/O. The only file in the client that knows the name. Content, canonical JSON, at most 4 entries:
/// `{"entries":[{"bundle_id":…,"launch_ms":…,"pid":…}],"v":1,"writer":{"pid":…,"start_ms":…}}`. ADR 0082: an
/// entry for Chromium's flag carries `"flag":"enhanced"` (after `bundle_id`); Electron's carries none, so a
/// record an older client wrote still reads.
public struct AXFlagJournal: AXFlagRecords {
    public static let prefix = "ax-flags-"
    public static let maxBytes = 4096
    public static let maxEntries = 4

    public let store: HeldInputStore
    public let writer: HeldInputContents.Writer

    public init(store: HeldInputStore, writer: HeldInputContents.Writer) {
        self.store = store
        self.writer = writer
    }

    public var name: String { Self.name(writer: writer) }

    public func write(_ keys: [LaunchKey]) throws {
        if keys.isEmpty { return try store.rawDelete(name, isName: Self.isName) }
        guard keys.count <= Self.maxEntries, let data = Self.encode(writer: writer, keys: keys) else {
            throw HeldInputStore.StoreError.io(errno: EFBIG)
        }
        try store.rawWrite(name, data, isName: Self.isName)
    }

    public static func name(writer: HeldInputContents.Writer) -> String {
        "\(prefix)\(writer.pid)-\(writer.startMs).json"
    }

    /// Exactly `ax-flags-<1 to 10 digits>-<1 to 16 digits>.json`.
    public static func isName(_ name: String) -> Bool {
        guard name.hasPrefix(prefix), name.hasSuffix(".json") else { return false }
        let parts = name.dropFirst(prefix.count).dropLast(".json".count).split(
            separator: "-", omittingEmptySubsequences: false)
        guard parts.count == 2, (1...10).contains(parts[0].count), (1...16).contains(parts[1].count) else {
            return false
        }
        return parts.allSatisfy { $0.allSatisfy { $0.isASCII && $0.isNumber } }
    }

    /// The writer a well-formed name claims; nil for any other name.
    public static func writer(fromName name: String) -> HeldInputContents.Writer? {
        guard isName(name) else { return nil }
        let parts = name.dropFirst(prefix.count).dropLast(".json".count).split(separator: "-")
        guard let pid = Int32(parts[0]), pid > 0, let start = Int64(parts[1]) else { return nil }
        return HeldInputContents.Writer(pid: pid, startMs: start)
    }

    /// Canonical bytes; nil when an entry is unusable or the result is over `maxBytes`.
    public static func encode(writer: HeldInputContents.Writer, keys: [LaunchKey]) -> Data? {
        guard keys.count <= maxEntries else { return nil }
        var entries: [String] = []
        for key in keys.sorted() {
            guard PrivateLatch.isBundleID(key.bundleID), key.pid > 0, key.launchMs >= 0 else { return nil }
            let flag = key.flag == .manualAccessibility ? "" : ",\"flag\":\"\(key.flag.rawValue)\""
            entries.append(
                "{\"bundle_id\":\"\(key.bundleID)\"\(flag),\"launch_ms\":\(key.launchMs),\"pid\":\(key.pid)}")
        }
        let text =
            "{\"entries\":[\(entries.joined(separator: ","))],\"v\":1,"
            + "\"writer\":{\"pid\":\(writer.pid),\"start_ms\":\(writer.startMs)}}"
        let data = Data(text.utf8)
        return data.count <= maxBytes ? data : nil
    }

    /// Strict: the bytes must be exactly what `encode` writes for what they hold (so duplicate keys,
    /// whitespace, floats, extra fields and trailing bytes are all invalid).
    public static func decode(_ data: Data) -> (writer: HeldInputContents.Writer, keys: [LaunchKey])? {
        guard data.count <= maxBytes,
            let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
            let writerObject = object["writer"] as? [String: Any],
            let writerPID = int(writerObject["pid"]), let start = int(writerObject["start_ms"]),
            let entries = object["entries"] as? [[String: Any]], entries.count <= maxEntries,
            let pid32 = Int32(exactly: writerPID), pid32 > 0
        else { return nil }
        var keys: [LaunchKey] = []
        for entry in entries {
            guard let bundle = entry["bundle_id"] as? String, let pid = int(entry["pid"]),
                let pidValue = Int32(exactly: pid), let launch = int(entry["launch_ms"])
            else { return nil }
            var flag = AXAppFlag.manualAccessibility
            if let raw = entry["flag"] {
                guard let name = raw as? String, let named = AXAppFlag(rawValue: name), named != flag else {
                    return nil
                }
                flag = named
            }
            keys.append(LaunchKey(pid: pidValue, bundleID: bundle, launchMs: launch, flag: flag))
        }
        let writer = HeldInputContents.Writer(pid: pid32, startMs: start)
        guard let canonical = encode(writer: writer, keys: keys), canonical == data,
            keys == keys.sorted(), Set(keys).count == keys.count
        else { return nil }
        return (writer, keys)
    }

    /// An integer value (a boolean is not one). Anything lossy is caught by the canonical comparison.
    private static func int(_ value: Any?) -> Int64? {
        guard let number = value as? NSNumber, CFGetTypeID(number) != CFBooleanGetTypeID() else { return nil }
        return Int64(number.stringValue)
    }
}
