import AppKit
import ApplicationServices
import CoreGraphics
import HCAppCore

/// Onboarding: the app's one file that reads and asks for macOS privacy permissions (OnboardingGuardrailTests).
/// `state` only preflights and never prompts; the app polls it while the onboarding window shows. `ask` and
/// `openSettings` run only from an onboarding button click (OnboardingWiring performs the model's effects).
/// handcuffs.app is the responsible process for its session tree, so its grants are the ones the client uses.
///
/// Checked 2026-12-23 against the macOS 27.3 SDK headers and Apple's docs:
/// - AXIsProcessTrusted (HIServices AXUIElement.h:84; never prompts) and AXIsProcessTrustedWithOptions with the
///   prompt option (:69, :71; "Prompting occurs asynchronously and does not affect the return value").
///   https://developer.apple.com/documentation/applicationservices/1460720-axisprocesstrusted
///   https://developer.apple.com/documentation/applicationservices/1459186-axisprocesstrustedwithoptions
/// - CGPreflightListenEventAccess / CGRequestListenEventAccess (CGEvent.h:399, :402; macOS 10.15+): Input
///   Monitoring. https://developer.apple.com/documentation/coregraphics/cgpreflightlisteneventaccess()
/// - CGPreflightScreenCaptureAccess / CGRequestScreenCaptureAccess (CGWindow.h:300, :308; macOS 10.15+): "A
///   previously denied process is not re-prompted; the user must enable access in System Settings".
///   https://developer.apple.com/documentation/coregraphics/cgpreflightscreencaptureaccess()
/// - Microphone: `SystemMicAccess` (AVAudioApplication recordPermission / requestRecordPermission, MicAccess.swift),
///   the app's existing one microphone read and request (G-V3), reused here rather than AVCaptureDevice.
final class SystemPermissions: PermissionProbe {
    /// kAXTrustedCheckOptionPrompt's documented key (a literal: the imported CF global isn't concurrency-safe).
    static let promptKey = "AXTrustedCheckOptionPrompt"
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

    /// The user clicked "Allow…": macOS shows its own prompt (first time only) and lists handcuffs in the pane.
    func ask(_ permission: Permission, done: @escaping () -> Void) {
        switch permission {
        case .accessibility:
            _ = AXIsProcessTrustedWithOptions([Self.promptKey: true] as CFDictionary)
            done()
        case .inputMonitoring:
            _ = CGRequestListenEventAccess()
            done()
        case .screenRecording:
            _ = CGRequestScreenCaptureAccess()
            done()
        case .microphone:
            mic.request { _ in done() }
        }
    }

    /// The user clicked "Open Settings": the permission's Privacy & Security pane.
    func openSettings(_ permission: Permission) {
        guard let url = URL(string: permission.settingsURL) else { return }
        NSWorkspace.shared.open(url)
    }
}
