import AppKit

/// Security pass MEDIUM (ADR 0082): whether VoiceOver is on. Then Chromium's `AXEnhancedUserInterface` is the
/// user's assistive technology's too, and our release never turns it off.
/// https://developer.apple.com/documentation/appkit/nsworkspace/isvoiceoverenabled (macOS 10.13+; checked
/// 2026-12-25).
enum AssistiveTech {
    // re-check MEDIUM: Switch Control relies on the same flag
    static let voiceOverOn: @Sendable () -> Bool = {
        NSWorkspace.shared.isVoiceOverEnabled || NSWorkspace.shared.isSwitchControlEnabled
    }
}
