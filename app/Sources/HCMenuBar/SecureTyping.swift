import Carbon.HIToolbox

/// ADR 0063 amendment (human 2026-12-22): whether some app has Secure Event Input on (a password field, a
/// terminal's secure keyboard entry). The same system-wide switch the client's stop tap reads (F035): while it is
/// on, Esc twice can't be seen, so Live is paused and the menu says so. Read-only; the app's second (and last)
/// Carbon use. https://developer.apple.com/library/archive/technotes/tn2150/_index.html
enum SecureTyping {
    static func isOn() -> Bool {
        IsSecureEventInputEnabled()
    }
}
