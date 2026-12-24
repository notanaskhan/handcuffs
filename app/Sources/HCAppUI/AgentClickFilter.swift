import AppKit
import HCAppCore

/// Security pass HIGH 2 (ADR 0068 amendment 2026-12-24): our panels drop every mouse event the agent posted
/// (`PanelHover.dropsAgentClick`: the client's marker in `eventSourceUserData`), so a click the agent aimed at the
/// app under a panel can never press the panel's own buttons. Called from each panel's `sendEvent`.
enum AgentClickFilter {
    static let mouseTypes: Set<NSEvent.EventType> = [
        .leftMouseDown, .leftMouseUp, .rightMouseDown, .rightMouseUp, .otherMouseDown, .otherMouseUp,
        .leftMouseDragged, .rightMouseDragged, .otherMouseDragged, .scrollWheel,
    ]

    /// True when the event must not reach the panel's views.
    static func drops(_ event: NSEvent) -> Bool {
        guard mouseTypes.contains(event.type) else { return false }
        return PanelHover.dropsAgentClick(userData: event.cgEvent?.getIntegerValueField(.eventSourceUserData))
    }
}
