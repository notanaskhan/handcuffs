/// `act.args`, discriminated by `op` (defs.schema.json `args` oneOf).
public enum ActArgs: Sendable, Equatable {
    case press
    case insert(text: String, at: InsertPosition)
    /// F063 (v1.11): written only if the field's UTF-16 units at the range are exactly `expect`'s.
    case replaceRange(text: String, location: Int, length: Int, expect: String)
    /// Single-line only (no `\n`).
    case set(text: String)
    case keys(combo: String)
    case scroll(direction: ScrollDirection, amount: Int)
    case pick(item: String)
    case launch(bundleId: String)

    public var op: Op {
        switch self {
        case .press: .press
        case .insert: .insert
        case .replaceRange: .replaceRange
        case .set: .set
        case .keys: .keys
        case .scroll: .scroll
        case .pick: .pick
        case .launch: .launch
        }
    }

    public enum Op: String, Codable, Sendable, CaseIterable {
        case press, insert, set, keys, scroll, pick, launch
        case replaceRange = "replace_range"
    }
}

public enum InsertPosition: String, Codable, Sendable {
    case end, start, selection
}

public enum ScrollDirection: String, Codable, Sendable {
    case up, down, left, right
}

extension ActArgs: Codable {
    // camelCase: the coders convert to/from snake_case (`bundleId` ↔ `bundle_id`).
    private enum CodingKeys: String, CodingKey {
        case op, text, at, location, length, expect, combo, direction, amount, item, bundleId
    }

    public init(from decoder: any Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        switch try c.decode(Op.self, forKey: .op) {
        case .press: self = .press
        case .insert:
            self = .insert(
                text: try c.decode(String.self, forKey: .text),
                at: try c.decode(InsertPosition.self, forKey: .at))
        case .replaceRange:
            self = .replaceRange(
                text: try c.decode(String.self, forKey: .text),
                location: try c.decode(Int.self, forKey: .location),
                length: try c.decode(Int.self, forKey: .length),
                expect: try c.decode(String.self, forKey: .expect))
        case .set: self = .set(text: try c.decode(String.self, forKey: .text))
        case .keys: self = .keys(combo: try c.decode(String.self, forKey: .combo))
        case .scroll:
            self = .scroll(
                direction: try c.decode(ScrollDirection.self, forKey: .direction),
                amount: try c.decode(Int.self, forKey: .amount))
        case .pick: self = .pick(item: try c.decode(String.self, forKey: .item))
        case .launch: self = .launch(bundleId: try c.decode(String.self, forKey: .bundleId))
        }
    }

    public func encode(to encoder: any Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(op, forKey: .op)
        switch self {
        case .press: break
        case .insert(let text, let at):
            try c.encode(text, forKey: .text)
            try c.encode(at, forKey: .at)
        case .replaceRange(let text, let location, let length, let expect):
            try c.encode(text, forKey: .text)
            try c.encode(location, forKey: .location)
            try c.encode(length, forKey: .length)
            try c.encode(expect, forKey: .expect)
        case .set(let text): try c.encode(text, forKey: .text)
        case .keys(let combo): try c.encode(combo, forKey: .combo)
        case .scroll(let direction, let amount):
            try c.encode(direction, forKey: .direction)
            try c.encode(amount, forKey: .amount)
        case .pick(let item): try c.encode(item, forKey: .item)
        case .launch(let bundleId): try c.encode(bundleId, forKey: .bundleId)
        }
    }
}

/// F063 (Rev 2 V14): an act's args never show typed or expected text in a description, a debug description or
/// a mirror (`dump`): the op, offsets and counts only, so no log line can carry them.
extension ActArgs: CustomStringConvertible, CustomDebugStringConvertible, CustomReflectable {
    public var description: String {
        switch self {
        case .press: "press"
        case .insert(let text, let at): "insert(text: \(text.count) chars, at: \(at.rawValue))"
        case .replaceRange(let text, let location, let length, let expect):
            "replace_range(text: \(text.count) chars, location: \(location), length: \(length), "
                + "expect: \(expect.count) chars)"
        case .set(let text): "set(text: \(text.count) chars)"
        case .keys: "keys"
        case .scroll(let direction, let amount): "scroll(\(direction.rawValue), \(amount))"
        case .pick(let item): "pick(item: \(item.count) chars)"
        case .launch: "launch"
        }
    }

    public var debugDescription: String { description }

    public var customMirror: Mirror { Mirror(self, children: ["args": description], displayStyle: .enum) }
}
