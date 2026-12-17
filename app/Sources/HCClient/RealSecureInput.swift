import Carbon.HIToolbox

/// F035: whether some app has Secure Event Input on (a password field, Terminal's Secure Keyboard Entry).
/// While it is, a session event tap receives no key events, so the stop gesture is blind (ADR 0020). The only
/// Carbon use in the app (static check); compiled, never called by tests (they inject a closure).
/// https://developer.apple.com/library/archive/technotes/tn2150/_index.html
public enum RealSecureInput {
    public static func isOn() -> Bool {
        IsSecureEventInputEnabled()
    }
}
