/// F120: every user-facing string of the Live switch, in our own wording (ADR 0057). Fixed text only.
extension AppText {
    public static let liveSwitchMenu = "Live switch…"
    public static let livePanelTitle = "Live"
    public static let liveOffLine = "Rehearsal: the agent shows what it would do and sends nothing."
    public static let liveOnLine =
        "Live: the agent acts in your apps. Click the switch, press Stop or Esc twice to end it."
    public static let liveTurningOn = "Turning on Live…"
    public static let liveNotReady = "Wait until the agent is ready."
    public static let liveExplanationTitle = "Turn on Live?"
    public static let liveExplanation = """
        In Live the agent really clicks and types in your apps, until you quit handcuffs or stop it. \
        Spending money, deleting, granting access and sending messages still ask you once first. \
        Press Esc twice or the Stop button at any time to end Live. \
        Every launch starts in Rehearsal again.
        """
    public static let liveTurnOn = "Turn on Live"
    public static let liveCancel = "Cancel"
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
        "Live didn't turn on. " + liveBlocked(block)
    }
}
