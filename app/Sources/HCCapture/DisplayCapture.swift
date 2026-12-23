import CoreGraphics
import Foundation

/// vision-core (docs/design/vision-first.md § 6): full-display capture behind a seam. The real backend is
/// `RealCaptureBackend` (the one file that references ScreenCaptureKit); tests use a fake.
public struct DisplayFacts: Sendable, Equatable {
    public var displayID: UInt32
    /// Global points, top-left origin.
    public var frame: CaptureRect

    public init(displayID: UInt32, frame: CaptureRect) {
        self.displayID = displayID
        self.frame = frame
    }
}

public protocol DisplayCaptureBackend: Sendable {
    func screenRecordingGranted() -> Bool
    /// The main display (index 0), or nil.
    func mainDisplay() async throws(CaptureBackendError) -> DisplayFacts?
    /// One display rendered at `size`, with every window of the excluded apps left out (`excluded(bundleID)`),
    /// optionally only `source` (display-local points, for a zoom).
    func captureDisplay(
        _ displayID: UInt32, size: PixelSize, source: CaptureRect?, excluded: @Sendable (String) -> Bool
    ) async throws(CaptureBackendError) -> CGImage
}

/// Apps whose windows never appear in a capture, and which, when in front, mean no capture at all: handcuffs
/// itself (every `dev.handcuffs*` process: overlay, step panel, cards), password managers, and the brain's
/// hard-deny system apps (tests/contract/test_capture_exclusions.py holds this list to hard_deny.toml).
public enum CaptureExclusions {
    public static let selfPrefix = "dev.handcuffs"
    public static let bundles: Set<String> = [
        // hard_deny.toml system_security
        "com.apple.systempreferences", "com.apple.Passwords", "com.apple.keychainaccess",
        "com.apple.SecurityAgent", "com.apple.LocalAuthentication.UIAgent",
        "com.apple.tcc.AuthorizationPromptService", "com.apple.EscrowSecurityAlert",
        "com.apple.security.Keychain-Circle-Notification", "com.apple.coreservices.uiagent",
        "com.apple.NetAuthAgent", "com.apple.DirectoryUtility", "com.apple.loginwindow",
        "com.apple.UserNotificationCenter", "com.apple.CoreLocationAgent", "com.apple.CertificateAssistant",
        "com.apple.AccessibilityUIServer", "com.apple.UniversalAccessControl", "com.apple.AppSSOAgent",
        "com.apple.authkit.AuthKitHeadlessUIHelper", "com.apple.ManagedClient", "com.apple.mcx.ProfileHelper",
        "com.apple.devicemanagementclient.alertagent", "com.apple.wifi.WiFiAgent",
        "com.apple.BluetoothUIServer", "com.apple.SetupAssistant", "com.apple.SoftwareUpdate",
        // notification banners: message previews and one-time codes (security pass MEDIUM 3)
        "com.apple.notificationcenterui",
        // password managers (design note § 6)
        "com.1password.1password", "com.agilebits.onepassword7", "com.agilebits.onepassword-osx",
        "com.bitwarden.desktop", "com.dashlane.dashlanephonefinal", "com.dashlane.Dashlane",
        "com.lastpass.LastPass", "org.keepassxc.keepassxc", "me.proton.pass.electron",
    ]

    /// Folded comparison; a listed id also covers anything nested under it on a dot boundary.
    public static func excluded(_ bundleID: String) -> Bool {
        let id = bundleID.lowercased()
        if id == selfPrefix || id.hasPrefix(selfPrefix + ".") { return true }
        return bundles.contains { listed in
            let base = listed.lowercased()
            return id == base || id.hasPrefix(base + ".")
        }
    }
}
