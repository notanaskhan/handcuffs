/// F120: every user-facing string of the Live switch, in our own wording (ADR 0058; ADR 0063: the app starts in
/// Live). Fixed text only.
extension AppText {
    /// The menu item that opens the switch's panel, named by where it goes.
    public static let liveMenuToRehearsal = "Switch to Rehearsal…"
    public static let liveMenuToLive = "Switch to Live…"
    public static let livePanelTitle = "Live"
    public static let liveOffLine =
        "Rehearsal: the agent shows what it would do and sends nothing. Click the switch to go Live."
    public static let liveOnLine = """
        Live: the agent acts in your apps. Paying, deleting, sending and quitting apps still ask you first. \
        Press Esc twice or Stop to end what it's doing; click the switch for Rehearsal.
        """
    public static let liveTurningOn = "Turning on Live…"
    public static let liveNotReady = "Wait until the agent is ready."
    /// The task bar's note while Live is acting (the bar never takes the keyboard then).
    public static let liveActingBar = "Live is acting. Stop it, or wait, to type a new task."

    /// Why the switch is off (disabled), or why the last attempt didn't turn Live on (a note).
    public static func liveBlocked(_ block: AppChannelCodec.LiveBlock) -> String {
        switch block {
        case .stopGesture:
            "Live needs the stop gesture (Esc twice). Allow handcuffs in System Settings > Privacy & Security > "
                + "Input Monitoring, and turn off secure keyboard entry in other apps."
        case .notTrusted:
            "Live needs Accessibility. Allow handcuffs in System Settings > Privacy & Security > Accessibility."
        case .unavailable: "Live isn't available right now. Try again in a moment."
        }
    }

    public static func liveRefusedNote(_ block: AppChannelCodec.LiveBlock) -> String {
        "Live didn't turn on, so handcuffs is in Rehearsal. " + liveBlocked(block)
    }

    /// ADR 0063: the menu's one line when Live was refused (the panel has the full reason).
    public static func liveRefusedMenu(_ block: AppChannelCodec.LiveBlock) -> String {
        switch block {
        case .stopGesture: "In Rehearsal: Live needs Input Monitoring (for Esc twice)"
        case .notTrusted: "In Rehearsal: Live needs Accessibility"
        case .unavailable: "In Rehearsal: Live isn't available right now"
        }
    }
}
