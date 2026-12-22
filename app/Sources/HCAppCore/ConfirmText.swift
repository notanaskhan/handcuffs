/// F153 (contract § 1.4; ADR 0053): the pop-up's wording, fixed and neutral (F112 re-skins it later). The trusted
/// lines are built from the card's trusted fields only (each already pattern-checked by the codec); the untrusted
/// fields are labelled by fixed words and shown as the brain escaped them, mark-capped (`CardText`), in the
/// untrusted box only. Nothing here is free text from the brain except those labelled untrusted fields.
extension AppText {
    public static let confirmHeader = "Confirmation needed"
    public static let headsUpHeader = "Heads-up · goes ahead in 3 s"
    public static let untrustedTitle = "From the screen and the plan, shown exactly:"
    public static let mustHint = "Click Yes or No · 30 s, then cancelled"
    public static let headsUpHint = "Click Now or Cancel · goes ahead in 3 s"

    public static func moreWaiting(_ n: Int) -> String { "+\(n) more waiting" }
}

public enum ConfirmText {
    public static func title(_ button: ConfirmCardModel.Button) -> String {
        switch button {
        case .yes: "Yes"
        case .no: "No"
        case .now: "Now"
        case .cancel: "Cancel"
        }
    }

    public static func trustedLines(_ show: AppChannelCodec.ConfirmShow) -> [String] {
        var lines = ["Action: \(show.action)"]
        for why in show.why {
            lines.append(why.text.map { "Why: \($0) (\(why.ruleID))" } ?? "Why: \(why.ruleID)")
        }
        if show.moreWhy > 0 { lines.append("Why: +\(show.moreWhy) more") }
        if let launch = show.launch { lines.append("Launches: \(launch)") }
        lines.append("Agent: \(show.agentID)")
        lines.append("App: \(show.bundleID)")
        let lineWord = show.lines == 1 ? "line" : "lines"
        let charWord = show.chars == 1 ? "character" : "characters"
        lines.append("Text: \(show.lines) \(lineWord) · \(show.chars) \(charWord)")
        return lines
    }

    public static func untrustedFields(_ show: AppChannelCodec.ConfirmShow) -> [String] {
        [
            "Agent name: \(CardText.capMarks(AgentName.shown(id: show.agentID, name: show.agentName) ?? show.agentName))",
            "App name: \(CardText.capMarks(show.appName))",
            "Target: \(show.target.isEmpty ? "(none)" : CardText.capMarks(show.target))",
        ]
    }
}
