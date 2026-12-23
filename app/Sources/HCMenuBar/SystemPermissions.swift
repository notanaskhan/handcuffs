import AppKit
import ApplicationServices
import CoreGraphics
import HCAppCore

/// Onboarding: the app's one file that reads macOS privacy permissions (OnboardingGuardrailTests). `state` only
/// preflights and never prompts; the app polls it while the onboarding window shows. It never shows the
/// Accessibility, Input Monitoring or Screen Recording prompts (TrustPromptGuardrailTests, HCCaptureTests,
/// G-T4 ban them app-wide): `openSettings` opens their pane instead. `askMicrophone` reuses the app's one
/// microphone request. Both run only from an onboarding button click (OnboardingWiring performs the effects).
/// handcuffs.app is the responsible process for its session tree, so its grants are the ones the client uses.
///
/// Checked 2026-12-23 against the macOS 27.3 SDK headers and Apple's docs:
/// - AXIsProcessTrusted (HIServices AXUIElement.h:84; never prompts; "Access can change at any time, so do not
///   cache the result"). https://developer.apple.com/documentation/applicationservices/1460720-axisprocesstrusted
/// - CGPreflightListenEventAccess (CGEvent.h:399, macOS 10.15+; "Checks whether the current process already has
///   event listening access"): Input Monitoring.
///   https://developer.apple.com/documentation/coregraphics/cgpreflightlisteneventaccess()
/// - CGPreflightScreenCaptureAccess (CGWindow.h:300; macOS 10.15+; "without prompting the user"). The request
///   (CGRequestScreenCaptureAccess) stays banned app-wide (HCCaptureTests); the row opens Settings instead.
///   https://developer.apple.com/documentation/coregraphics/cgpreflightscreencaptureaccess()
/// - Microphone: `SystemMicAccess` (AVAudioApplication recordPermission / requestRecordPermission, MicAccess.swift),
///   the app's existing one microphone read and request (G-V3), reused here rather than AVCaptureDevice.
final class SystemPermissions: PermissionProbe {
    let mic: MicAccess

    init(mic: MicAccess) { self.mic = mic }

    func state(_ permission: Permission) -> PermissionState {
        switch permission {
        case .accessibility: AXIsProcessTrusted() ? .granted : .missing
        case .inputMonitoring: CGPreflightListenEventAccess() ? .granted : .missing
        case .screenRecording: CGPreflightScreenCaptureAccess() ? .granted : .missing
        case .microphone:
            switch mic.status() {
            case .granted: .granted
            case .denied: .missing
            case .undetermined: .undetermined
            }
        }
    }

    /// The user clicked the microphone's "Allow…": the system prompt (SystemMicAccess's one request, G-V3).
    func askMicrophone(done: @escaping () -> Void) {
        mic.request { _ in done() }
    }

    /// The user clicked "Open Settings": the permission's Privacy & Security pane.
    func openSettings(_ permission: Permission) {
        guard let url = URL(string: permission.settingsURL) else { return }
        NSWorkspace.shared.open(url)
    }
}
