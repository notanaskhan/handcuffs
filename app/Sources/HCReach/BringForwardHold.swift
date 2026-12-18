import Foundation

// F053 (ADR 0037, contract docs/sprints/F053.md Rev 3 § 3.1): the hold between the bring step and the restore
// step. A bring with `hold: true` that reaches the target hands back a `HoldRecord` instead of putting home
// back; `BringForward.release(_:movedAway:)` is the one bounded restore step for it.

/// What one held bring-forward brought forward, and from where. Made only by `BringForward.run` (guardrail
/// `BringForwardHoldGuardrailTests`); the client keeps it in its one `HoldSlot` until the restore step.
public struct HoldRecord: Sendable, Equatable {
    public var agent: String
    public var actionID: String
    /// The app brought forward (pid, bundle id and launch date as checked at the bring step).
    public var target: ActivationFacts
    /// The user's app that was in front before (pid, bundle id and launch date).
    public var home: ActivationFacts

    public init(agent: String, actionID: String, target: ActivationFacts, home: ActivationFacts) {
        self.agent = agent
        self.actionID = actionID
        self.target = target
        self.home = home
    }
}

/// Why a restore step left everything alone (`bring_back_done.reason`, protocol v1.5). A closed set.
public enum ReleaseReason: String, Sendable, Equatable, CaseIterable {
    /// The user moved away (or took over) since the hold began, or another app or home is in front now.
    case userMoved = "user_moved"
    case secureInput = "secure_input"
    /// Home quit, or its pid now belongs to another launch.
    case homeGone = "home_gone"
    /// A frontmost read was unknown, timed out or the three reads disagreed; or home never came back.
    case unknownFront = "unknown_front"
}

/// The result of one restore step (`bring_back_done.status`).
public enum ReleaseResult: Sendable, Equatable {
    /// Home was activated once and seen in front `returnUs` after the activate call.
    case restored(returnUs: Int64)
    /// Nothing was activated (or the one activation was not confirmed).
    case leftAlone(ReleaseReason)
    /// There was no hold to restore (none, already released, or not this action's).
    case none
}

/// F053 restore-step bounds (contract Rev 3 § 3.1: hard cap 650 ms on the engine clock).
public enum ReleaseLimits {
    /// No activation starts after this much time since the restore step began.
    public static let startDeadline: Duration = .milliseconds(500)
    /// The hard cap for one restore step, including every read timing out.
    public static let cap: Duration = .milliseconds(650)
}
