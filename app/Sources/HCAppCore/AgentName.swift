import Synchronization

/// Graphite (human 2026-12-22, docs/design.md): the name the user sees for an agent. The built-in agent (id
/// `agt_cli`, profile name `cli`) is shown under one configurable display name, "Housefly" unless the user set
/// another (`defaults write <app> HCAgentDisplayName <name>`). Any other agent shows its own profile name. Agent
/// ids, profiles and the protocol are unchanged: this is display only, and it never reaches the brain.
public enum AgentName {
    public static let defaultName = "Housefly"
    public static let defaultsKey = "HCAgentDisplayName"
    public static let builtinID = "agt_cli"
    public static let builtinProfileName = "cli"
    /// A configured name is cut to this many characters (after `AppText.sanitise`).
    public static let maxLength = 24

    private static let configured = Mutex<String>(defaultName)

    /// The built-in agent's display name now.
    public static var current: String { configured.withLock { $0 } }

    /// Sets the display name from settings; nil, empty or unusable text keeps "Housefly".
    public static func configure(_ name: String?) {
        let shown = clean(name) ?? defaultName
        configured.withLock { $0 = shown }
    }

    /// The configured value cleaned like every shown string, or nil when nothing usable is left.
    public static func clean(_ name: String?) -> String? {
        guard let name else { return nil }
        let shown = AppText.sanitise(name, max: maxLength)
        return shown == "?" ? nil : shown
    }

    /// What to show for an agent the brain named: the display name for the built-in agent, else its own name.
    public static func shown(id: String?, name: String?) -> String? {
        if id == builtinID || (id == nil && name == builtinProfileName) { return current }
        return name
    }
}
