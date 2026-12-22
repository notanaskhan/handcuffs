/// The rungs the activation probe can force on their own (F052 batch A; fix-f053-activation, contract addendum
/// docs/sprints/F053-activation.md § 4). `fromSource` and `plain` are the production ladder's rungs (ADR 0024).
/// `axFrontmost` and `workspaceOpen` are probe-only measurements: the production ladder (`ActivationRung`) has
/// no case for them, and their requests are made only by `hc-bring-check`'s probe-only file (static checks in
/// BringForwardScan). Adopting either in the engine needs an ADR 0024 amendment and a human decision.
public enum ProbeRung: String, Sendable, Equatable, CaseIterable {
    case fromSource = "from_source"
    case plain
    /// `AXUIElementSetAttributeValue(app, kAXFrontmostAttribute, true)` (candidate C1).
    case axFrontmost = "ax_frontmost"
    /// `NSWorkspace.openApplication(at:configuration:)` with `activates = true`, running app only (candidate C2).
    case workspaceOpen = "workspace_open"

    /// The production ladder rung this probe rung forces, or nil for a probe-only rung.
    public var ladder: ActivationRung? {
        switch self {
        case .fromSource: .fromSource
        case .plain: .plain
        case .axFrontmost, .workspaceOpen: nil
        }
    }
}
