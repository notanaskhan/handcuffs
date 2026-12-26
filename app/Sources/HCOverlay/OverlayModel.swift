import Foundation
import HCProtocol

/// F069 (docs/sprints/F069.md § 2.3, Rev 2 R2.11-R2.12): the character cursor's state, without AppKit. The
/// host applies every `overlay` message here (under its lock) and hands the commands to the renderer on main.
/// - One panel per agent id, at most `maxPanels`; the first message for a new agent creates its panel hidden.
/// - `agt_session` with a null cursor hides every panel; it never gets a panel of its own.
/// - After `stopAll()` nothing is shown again in this process (one Live period per process, F036).
public struct OverlayModel: Sendable {
    public static let maxPanels = 8
    public static let sessionAgent = HCMessage.sessionAgent

    public private(set) var agents: [String] = []
    public private(set) var isLatched = false
    /// Set once, the first time a message for one agent too many was dropped.
    public private(set) var overflowed = false

    public init() {}

    /// vision-p2 (ADR 0076): the most characters of the notice drawn beside the cursor.
    public static let labelMax = 40

    /// The label drawn beside the cursor: the notice (the brain's fixed templates, e.g. "Housefly · Clicking"),
    /// with control and format characters removed, trimmed, at most `labelMax` characters (longer ends in "…").
    public static func label(_ notice: String?) -> String? {
        guard let notice else { return nil }
        let kept = String(
            String.UnicodeScalarView(
                notice.unicodeScalars.filter {
                    !CharacterSet.controlCharacters.contains($0) && $0.properties.generalCategory != .format
                })
        ).trimmingCharacters(in: .whitespaces)
        guard !kept.isEmpty else { return nil }
        return kept.count <= labelMax ? kept : String(kept.prefix(labelMax - 1)) + "…"
    }

    /// The commands for one `overlay` message from `agent`.
    public mutating func apply(cursor: Point?, colour: String, agent: String, notice: String? = nil)
        -> [OverlayCommand]
    {
        if agent == Self.sessionAgent { return cursor == nil ? [.hideAll] : [] }
        guard !isLatched else { return [] }
        var commands: [OverlayCommand] = []
        if !agents.contains(agent) {
            guard agents.count < Self.maxPanels else {
                overflowed = true
                return []
            }
            agents.append(agent)
            commands.append(.create(agent: agent))
        }
        if let cursor {
            commands.append(
                .place(
                    agent: agent, x: cursor.x, y: cursor.y, colour: OverlayColour.parse(colour),
                    label: Self.label(notice)))
        } else {
            commands.append(.hide(agent: agent))
        }
        return commands
    }

    /// Every stop path: hide everything and show nothing again.
    public mutating func stopAll() -> [OverlayCommand] {
        isLatched = true
        return [.hideAll]
    }
}

/// What the renderer does on main. `place` points are in AX global space (top-left of the primary display).
public enum OverlayCommand: Equatable, Sendable {
    case create(agent: String)
    /// vision-p2: `label` is drawn beside the cursor (nil: none).
    case place(agent: String, x: Int, y: Int, colour: OverlayColour, label: String? = nil)
    case hide(agent: String)
    case hideAll

    var agent: String? {
        switch self {
        case .create(let agent), .place(let agent, _, _, _, _), .hide(let agent): agent
        case .hideAll: nil
        }
    }

    var isVisibility: Bool {
        switch self {
        case .place, .hide: true
        case .create, .hideAll: false
        }
    }

    /// Coalesces a burst: every `create` is kept in order; only the newest place/hide per agent is drawn, and a
    /// `hideAll` drops every earlier place/hide.
    public static func compact(_ commands: [OverlayCommand]) -> [OverlayCommand] {
        var out: [OverlayCommand] = []
        for command in commands {
            switch command {
            case .create:
                if !out.contains(command) { out.append(command) }
            case .hideAll:
                out.removeAll { $0.isVisibility || $0 == .hideAll }
                out.append(command)
            case .place, .hide:
                out.removeAll { $0.isVisibility && $0.agent == command.agent }
                out.append(command)
            }
        }
        return out
    }
}

/// The agent colour from the wire's `#rrggbb` (schema: lower-case hex); anything else draws the default.
public struct OverlayColour: Equatable, Sendable {
    public let red: Double
    public let green: Double
    public let blue: Double

    /// The default agent colour (the brain's OVERLAY_COLOUR, until F152 gives one source for both).
    public static let fallback = OverlayColour(red: 0x4f / 255, green: 0x7c / 255, blue: 0xff / 255)

    public init(red: Double, green: Double, blue: Double) {
        self.red = red
        self.green = green
        self.blue = blue
    }

    public init?(hex: String) {
        let digits = Array(hex.utf8)
        guard digits.count == 7, digits[0] == UInt8(ascii: "#") else { return nil }
        var values: [Double] = []
        for index in stride(from: 1, to: 7, by: 2) {
            guard let high = Self.nibble(digits[index]), let low = Self.nibble(digits[index + 1]) else {
                return nil
            }
            values.append(Double(high * 16 + low) / 255)
        }
        self.init(red: values[0], green: values[1], blue: values[2])
    }

    public static func parse(_ hex: String) -> OverlayColour { OverlayColour(hex: hex) ?? .fallback }

    /// Graphite's signal accent (light / dark), drawn in place of the default agent colour.
    public static let signal = OverlayColour(red: 0xC4 / 255, green: 0x47 / 255, blue: 0x0A / 255)
    public static let signalDark = OverlayColour(red: 1, green: 0x8A / 255, blue: 0x3D / 255)

    private static func nibble(_ byte: UInt8) -> Int? {
        switch byte {
        case UInt8(ascii: "0")...UInt8(ascii: "9"): Int(byte - UInt8(ascii: "0"))
        case UInt8(ascii: "a")...UInt8(ascii: "f"): Int(byte - UInt8(ascii: "a")) + 10
        default: nil
        }
    }
}
