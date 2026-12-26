import Foundation

/// F101: every user-facing string of the menu-bar app, in one place, in our own wording (no other product's
/// names or copy). Untrusted strings (an app's name from its bundle, an agent name from a profile) only ever
/// appear through `sanitise` inside the fixed templates here, never on their own, never in the status button.
public enum AppText {
    public static let rehearsalLine = "Rehearsal — nothing is sent to your apps"
    public static let liveLine = "Live — acts in your apps"
    public static let liveBadge = "LIVE"
    public static let starting = "Starting…"
    /// fix-actions: a task submitted while the brain starts is kept and sent once it is ready.
    public static let queuedUntilReady = "Starting… your task runs as soon as Housefly is ready."
    /// fix-actions: the bar found an app to work in at submit; it is shown before anything is sent.
    public static func confirmTarget(_ name: String) -> String {
        "It will work in \(sanitise(name, max: 40)). Press Return or Send again to start."
    }
    public static let ready = "Ready"
    public static let stopping = "Stopping…"
    public static let brainDidNotStart = "The brain didn't start"
    public static let noBrain = "The brain isn't installed where this build expects it"
    public static let otherSession = "Another handcuffs session is running"
    public static let otherSessionHint = "If this persists, end the old hc process in Activity Monitor"
    public static let unexpectedLive = "Stopped: the session reported Live without being asked"
    public static let stop = "Stop"
    public static let retry = "Try again"
    public static let quit = "Quit handcuffs"
    public static var defaultAgent: String { AgentName.current }  // Graphite: "Housefly" unless configured
    public static let rehearsalLabel = "handcuffs, Rehearsal"
    public static let liveLabel = "handcuffs, Live"

    public static func working(in app: String) -> String { "Working in \(sanitise(app))" }

    /// F188 D6: the Sends and Spends labels the brain's gate uses, fixed text (the `hc run` line's wording).
    public static func labelsLine(sends: Bool, spends: Bool) -> String {
        let on = "on (asks once)"
        return "Sends: \(sends ? on : "off") · Spends: \(spends ? on : "off")"
    }

    public static func header(agent: String?) -> String { agent.map(sanitise) ?? defaultAgent }

    public static func build(signing: String) -> String { "Dev build · \(signing)" }

    public static let maxShown = 40

    /// Drops C0/C1 controls, bidi controls and other format characters, collapses whitespace, caps the length.
    /// Empty after that → "?".
    public static func sanitise(_ text: String) -> String { sanitise(text, max: maxShown) }

    /// F102: the same rule with another cap (the bar's partial transcript shows up to 200 scalars).
    public static func sanitise(_ text: String, max: Int) -> String {
        var kept = ""
        var lastWasSpace = false
        for scalar in text.unicodeScalars {
            if isHidden(scalar) { continue }
            if CharacterSet.whitespacesAndNewlines.contains(scalar) {
                if !lastWasSpace && !kept.isEmpty { kept.append(" ") }
                lastWasSpace = true
                continue
            }
            kept.unicodeScalars.append(scalar)
            lastWasSpace = false
        }
        while kept.hasSuffix(" ") { kept.removeLast() }
        if kept.isEmpty { return "?" }
        if kept.count > max { return String(kept.prefix(max)) + "…" }
        return kept
    }

    static func isHidden(_ scalar: Unicode.Scalar) -> Bool {
        let value = scalar.value
        if value < 0x20 || (0x7F...0x9F).contains(value) {
            return !(value == 0x09 || value == 0x0A || value == 0x0D)
        }
        if (0x202A...0x202E).contains(value) || (0x2066...0x2069).contains(value) { return true }
        if value == 0x200E || value == 0x200F || value == 0x061C { return true }
        return scalar.properties.generalCategory == .format
    }
}
