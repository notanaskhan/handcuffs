import Foundation

/// F057 (docs/sprints/F057.md § 2.3, ADR 0040): what one `AXUIElementPerformAction(_, kAXPressAction)` call
/// returned. Only `success` and `cannotComplete` may have pressed; neither proves anything on its own (spec B-9),
/// so the read-back decides. Codes from AXError.h.
public enum PressCode: Equatable, Sendable {
    case success
    /// kAXErrorCannotComplete (-25204): messaging failed or timed out; "does not necessarily mean that the
    /// function has failed". Never retried (a retry could press twice).
    case cannotComplete
    /// kAXErrorActionUnsupported (-25206).
    case actionUnsupported
    /// kAXErrorNotImplemented (-25208).
    case notImplemented
    /// kAXErrorInvalidUIElement (-25202): the element is gone; nothing was pressed.
    case invalidElement
    case other(Int32)

    public init(code: Int32) {
        self =
            switch code {
            case 0: .success
            case AXBackendError.cannotComplete: .cannotComplete
            case -25_206: .actionUnsupported
            case -25_208: .notImplemented
            case AXBackendError.invalidElement: .invalidElement
            default: .other(code)
            }
    }
}

extension AXBackendError {
    /// kAXErrorInvalidUIElement: the element no longer exists.
    public static let invalidElement: Int32 = -25_202

    public var isInvalidElement: Bool { code == Self.invalidElement }
}

/// An element-valued attribute the read-back follows (one IPC call each).
public enum AXLink: Sendable, Equatable {
    /// `kAXParentAttribute` of an element.
    case parent
    /// `kAXWindowAttribute` of an element.
    case window
    /// `kAXFocusedWindowAttribute` of the app element. (The focused element is `AXBackend.focusedElement`, the
    /// one reader of `kAXFocusedUIElementAttribute`, fix-focus-flag.)
    case focusedWindow
    /// fix-actions: `kAXMinimizeButtonAttribute` of a window (the window tool's second minimize route).
    case minimizeButton
}

/// F057: the walk's read-only seam plus the press. Separate from `AXBackend` so the walk can never press.
/// Every method except `ownerPID` is one IPC call to the app.
public protocol AXPressBackend: AXBackend {
    /// `AXUIElementGetPid` (no IPC); nil when it fails.
    func ownerPID(of node: AXNode) -> Int32?
    /// `AXUIElementCopyActionNames`; nil when unsupported.
    func actionNames(of node: AXNode) throws -> [String]?
    /// `kAXIdentifierAttribute` (at most 64 UTF-16 units bridged); nil when unsupported or longer.
    func identifier(of node: AXNode) throws -> String?
    /// One element-valued attribute; nil when there is none.
    func linked(_ node: AXNode, _ link: AXLink) throws -> AXNode?
    /// `AXUIElementPerformAction(node, action)` for one of the closed `AXActName`s: the only act actions in
    /// app/Sources (bring-forward also raises the target window, HCReach/RealAXRaise). Callers make at most one
    /// call that may have acted per act and never retry one (pointer-click ladder, ADR 0071).
    func press(_ node: AXNode, _ action: AXActName) -> PressCode
}

/// pointer-click (ADR 0071): the AX actions a tap's click ladder may perform. Closed on purpose.
public enum AXActName: Sendable, Hashable {
    /// `kAXPressAction`, "Simulate clicking the UIElement, such as a button".
    case press
    /// `kAXShowMenuAction`: opens a pop-up or menu button's menu.
    case showMenu
    /// `kAXPickAction`: selects a menu item ("Select the UIElement, such as a menu item").
    case pick

    /// The action's name as the element lists it (`AXUIElementCopyActionNames`).
    public var name: String {
        switch self {
        case .press: "AXPress"
        case .showMenu: "AXShowMenu"
        case .pick: "AXPick"
        }
    }
}

/// pointer-click (ADR 0071): the one AX selection write (`kAXSelectedAttribute = true`), for a tap on a
/// selectable row or cell (a sidebar, a list, a table). Separate from the press seam so nothing else can write.
public protocol AXSelectBackend {
    /// Sets `kAXSelectedAttribute` to true on the element (one IPC call). Throws on failure.
    func select(_ node: AXNode) throws
}
