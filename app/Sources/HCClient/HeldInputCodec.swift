import Foundation
import HCInput

/// What one held-input file says (F033, ADR 0011): who wrote it, in which mode, and what that writer
/// still held, each entry with the identity of the app it was pressed in.
public struct HeldInputContents: Equatable, Sendable {
    public struct Writer: Equatable, Sendable {
        public var pid: Int32
        /// The writer's own process start, whole ms since 1970 (`ProcessFacts.startMillis`).
        public var startMs: Int64

        public init(pid: Int32, startMs: Int64) {
            self.pid = pid
            self.startMs = startMs
        }
    }

    public struct Record: Equatable, Sendable {
        public var entry: HeldEntry
        public var identity: AppIdentity

        public init(entry: HeldEntry, identity: AppIdentity) {
            self.entry = entry
            self.identity = identity
        }
    }

    /// The only mode a replay accepts.
    public static let live = "live"

    public var mode: String
    public var writer: Writer
    public var records: [Record]

    public init(mode: String, writer: Writer, records: [Record]) {
        self.mode = mode
        self.writer = writer
        self.records = records
    }
}

/// The held-input file format, version 1. Strict both ways: every entry is `op: release` (an entry is only
/// ever something to release, never something to press), exact key sets, typed values, at most
/// `HeldLedger.capacity` entries, no repeated (input, pid), at most `maxBytes`. Anything else decodes to
/// nil and the whole file is refused. No keycode names, typed text or screen text: only what is held.
public enum HeldInputCodec {
    public static let maxBytes = 16 * 1024
    static let topKeys: Set<String> = ["v", "mode", "writer", "entries"]
    static let writerKeys: Set<String> = ["pid", "start_ms"]
    static let commonKeys: Set<String> = ["op", "agent", "kind", "pid", "bundle", "launch"]
    static let modifierNames: [Modifier: String] = [
        .command: "command", .shift: "shift", .option: "option", .control: "control", .function: "function",
    ]

    public static func encode(_ contents: HeldInputContents) throws -> Data {
        let entries = contents.records.map(entryObject)
        let object: [String: Any] = [
            "v": 1, "mode": contents.mode,
            "writer": ["pid": Int(contents.writer.pid), "start_ms": contents.writer.startMs],
            "entries": entries,
        ]
        let data = try JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
        guard data.count <= maxBytes else { throw CocoaError(.fileWriteOutOfSpace) }
        return data
    }

    public static func decode(_ data: Data) -> HeldInputContents? {
        guard data.count <= maxBytes,
            let top = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
            Set(top.keys) == topKeys, int(top["v"]) == 1,
            let mode = top["mode"] as? String, isMode(mode),
            let writerObject = top["writer"] as? [String: Any], Set(writerObject.keys) == writerKeys,
            let writerPid = pid(writerObject["pid"]), let startMs = int(writerObject["start_ms"]),
            startMs >= 0,
            let list = top["entries"] as? [Any], list.count <= HeldLedger.capacity
        else { return nil }
        var records: [HeldInputContents.Record] = []
        for item in list {
            guard let object = item as? [String: Any], let record = record(object),
                !records.contains(where: {
                    $0.entry.input == record.entry.input && $0.entry.pid == record.entry.pid
                })
            else { return nil }
            records.append(record)
        }
        return HeldInputContents(
            mode: mode, writer: .init(pid: writerPid, startMs: startMs), records: records)
    }

    // MARK: - Entries

    static func entryObject(_ record: HeldInputContents.Record) -> [String: Any] {
        let entry = record.entry
        var object: [String: Any] = [
            "op": "release", "agent": entry.agent, "pid": Int(entry.pid),
            "bundle": record.identity.bundle.map { $0 as Any } ?? NSNull(),
            "launch": record.identity.launchMs.map { $0 as Any } ?? NSNull(),
        ]
        switch entry.input {
        case .key(let code):
            object["kind"] = "key"
            object["code"] = Int(code)
        case .modifier(let modifier):
            object["kind"] = "modifier"
            object["modifier"] = modifierNames[modifier]
        case .button(let button):
            object["kind"] = "button"
            object["button"] = buttonNumber(button)
            object["x"] = entry.location?.x ?? 0
            object["y"] = entry.location?.y ?? 0
        }
        return object
    }

    static func record(_ object: [String: Any]) -> HeldInputContents.Record? {
        guard object["op"] as? String == "release", let agent = object["agent"] as? String, isAgent(agent),
            let kind = object["kind"] as? String, let pid = pid(object["pid"]),
            let bundle = optionalBundle(object["bundle"]), let launch = optionalInt(object["launch"])
        else { return nil }
        let input: HeldInput
        var location: InputPoint?
        switch kind {
        case "key":
            guard Set(object.keys) == commonKeys.union(["code"]), let code = int(object["code"]),
                (0...127).contains(code)
            else { return nil }
            input = .key(UInt16(code))
        case "modifier":
            guard Set(object.keys) == commonKeys.union(["modifier"]),
                let name = object["modifier"] as? String,
                let modifier = modifierNames.first(where: { $0.value == name })?.key
            else { return nil }
            input = .modifier(modifier)
        case "button":
            guard Set(object.keys) == commonKeys.union(["button", "x", "y"]),
                let number = int(object["button"]),
                let button = mouseButton(number), let x = double(object["x"]), let y = double(object["y"])
            else { return nil }
            input = .button(button)
            location = InputPoint(x: x, y: y)
        default:
            return nil
        }
        guard input.isValid else { return nil }
        return HeldInputContents.Record(
            entry: HeldEntry(input: input, pid: pid, agent: agent, location: location),
            identity: AppIdentity(bundle: bundle.value, launchMs: launch.value))
    }

    static func buttonNumber(_ button: MouseButton) -> Int {
        switch button {
        case .left: 0
        case .right: 1
        case .other(let number): Int(number)
        }
    }

    static func mouseButton(_ number: Int64) -> MouseButton? {
        switch number {
        case 0: .left
        case 1: .right
        case 2...31: .other(UInt8(number))
        default: nil
        }
    }

    // MARK: - Typed values (a JSON bool is never a number, a float is never an int)

    struct MaybeNull<T> {
        var value: T?
    }

    static func number(_ value: Any?) -> NSNumber? {
        guard let number = value as? NSNumber, CFGetTypeID(number) != CFBooleanGetTypeID() else { return nil }
        return number
    }

    static func int(_ value: Any?) -> Int64? {
        guard let number = number(value), !CFNumberIsFloatType(number) else { return nil }
        return number.int64Value
    }

    static func double(_ value: Any?) -> Double? {
        guard let number = number(value), number.doubleValue.isFinite else { return nil }
        return number.doubleValue
    }

    static func pid(_ value: Any?) -> Int32? {
        guard let raw = int(value), (1...Int64(Int32.max)).contains(raw) else { return nil }
        return Int32(raw)
    }

    static func optionalInt(_ value: Any?) -> MaybeNull<Int64>? {
        if value is NSNull { return MaybeNull(value: nil) }
        guard let raw = int(value), raw >= 0 else { return nil }
        return MaybeNull(value: raw)
    }

    static func optionalBundle(_ value: Any?) -> MaybeNull<String>? {
        if value is NSNull { return MaybeNull(value: nil) }
        guard let text = value as? String, PrivateLatch.isBundleID(text) else { return nil }
        return MaybeNull(value: text)
    }

    static func isMode(_ text: String) -> Bool {
        (1...16).contains(text.utf8.count) && text.utf8.allSatisfy { (0x61...0x7A).contains($0) }
    }

    /// `agt_` + 1–64 of `[A-Za-z0-9_-]` (the envelope's agent pattern).
    static func isAgent(_ text: String) -> Bool {
        let bytes = Array(text.utf8)
        guard bytes.count >= 5, bytes.count <= 68, text.hasPrefix("agt_") else { return false }
        return bytes.dropFirst(4).allSatisfy { byte in
            (0x41...0x5A).contains(byte) || (0x61...0x7A).contains(byte) || (0x30...0x39).contains(byte)
                || byte == 0x5F || byte == 0x2D
        }
    }
}
