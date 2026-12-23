/// Onboarding (launch.md § P item 3, § V): the four macOS privacy permissions handcuffs uses, as plain data. The
/// real reads live in one app file (HCMenuBar/SystemPermissions.swift, TCC preflight APIs only); tests use a fake
/// probe. Reading a state never prompts. Only the microphone is ever asked for (its existing request, on a
/// click); the other three are turned on in System Settings, opened from a click.
public enum Permission: String, CaseIterable, Sendable {
    case accessibility, inputMonitoring, screenRecording, microphone

    /// What handcuffs can't do without it.
    public enum Need: Sendable, Equatable {
        case required  // nothing works without it
        case live  // the double-Esc stop; Live stays off without it
        case vision  // screenshots for the computer-use path
        case optional  // voice only; typing still works
    }

    public var need: Need {
        switch self {
        case .accessibility: .required
        case .inputMonitoring: .live
        case .screenRecording: .vision
        case .microphone: .optional
        }
    }

    /// The System Settings pane for this permission (Privacy & Security). These `x-apple.systempreferences`
    /// anchors are not in Apple's API reference; they are the long-standing pane identifiers System Settings
    /// still answers on macOS 26/27 (Privacy_ListenEvent is Input Monitoring, Privacy_ScreenCapture is
    /// Screen & System Audio Recording). Opened only from a click.
    public var settingsURL: String {
        // Whole literals: an attribute-like name is never assembled from pieces (HCClientTests FlagScan).
        switch self {
        case .accessibility: "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"
        case .inputMonitoring: "x-apple.systempreferences:com.apple.preference.security?Privacy_ListenEvent"
        case .screenRecording: "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"
        case .microphone: "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone"
        }
    }
}

/// A permission as the preflight reads it. Only the microphone can tell "never asked" (`undetermined`) from
/// "off"; the other three report granted or not.
public enum PermissionState: Sendable, Equatable {
    case granted
    case undetermined
    case missing
}

/// The app's permission reads (HCMenuBar/SystemPermissions.swift; a fake in tests). Never prompts.
public protocol PermissionProbe: AnyObject {
    func state(_ permission: Permission) -> PermissionState
}

/// How handcuffs was started. macOS gives privacy grants to the *responsible* app: started from Finder or the
/// Dock that is handcuffs; started from a shell it can be the terminal, so the grants the user turns on for
/// handcuffs don't apply. Public signals only: a Finder/Dock/`open` launch has launchd (pid 1) as its parent and
/// no terminal variables; a shell-started binary has the shell as parent or inherits TERM / TERM_PROGRAM.
public enum LaunchOrigin: Sendable, Equatable {
    case app
    case terminal

    public static func detect(parentPID: Int32, environment: [String: String]) -> LaunchOrigin {
        if parentPID != 1 { return .terminal }
        if environment["TERM_PROGRAM"] != nil || environment["TERM"] != nil { return .terminal }
        return .app
    }
}
