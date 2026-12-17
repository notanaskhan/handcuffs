import Foundation

/// Text, value and frame normalisation for rows. Pure functions, no backend calls.
enum WalkNormalize {
    /// The schema caps every text field at 2000 code points (unicode scalars).
    static let textCap = 2_000
    static let coordinateLimit = 1_000_000.0
    /// Role and subrole are read with this small bound (valid roles are at most 64 letters, AXRoles).
    static let roleCap = 64

    /// Whether a string read with `roleCap` reached the backend's cut (`2 * roleCap` UTF-16 units), so its
    /// tail, which could hold `AXSecureTextField` behind padding, may be missing. Such a role or subrole
    /// is unverifiable and fails closed (F023 security review). The UTF-16 count is O(length), and the
    /// backend cut keeps the length at most `2 * roleCap` units.
    static func mayBeCut(_ value: AXAttrValue) -> Bool {
        guard case .string(let text) = value else { return false }
        return text.utf16.count >= 2 * roleCap
    }

    /// O(cap), never O(length) (F023 Rev 2 item 7): only the first `textCap + 1` scalars are looked at.
    static func cap(_ text: String) -> String {
        let head = text.unicodeScalars.prefix(textCap + 1)
        guard head.count > textCap else { return text }
        var view = String.UnicodeScalarView()
        view.append(contentsOf: head.prefix(textCap))
        return String(view)
    }

    /// Capped first (huge strings are never trimmed whole), then trimmed; nil when empty.
    static func label(_ value: AXAttrValue) -> String? {
        guard case .string(let raw) = value else { return nil }
        let trimmed = cap(raw).trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? nil : trimmed
    }

    /// Value as a string: toggles `0`/`1`, sliders as a decimal integer, everything else only if a string.
    static func value(_ value: AXAttrValue, role: String) -> String? {
        if AXRoles.toggles.contains(role) {
            switch value {
            case .bool(let on): return on ? "1" : "0"
            case .number(let number) where number == 0 || number == 1: return number == 0 ? "0" : "1"
            default: return nil
            }
        }
        if role == AXRoles.slider {
            guard case .number(let number) = value, number.isFinite else { return nil }
            return String(clamp(number, -coordinateLimit, coordinateLimit))
        }
        guard case .string(let text) = value else { return nil }
        return cap(text)
    }

    /// Clamped frame, or nil when any component is not finite (the caller counts an error).
    static func frame(_ rect: AXRect) -> WalkFrame? {
        let parts = [rect.x, rect.y, rect.width, rect.height]
        guard parts.allSatisfy(\.isFinite) else { return nil }
        return WalkFrame(
            x: clamp(rect.x, -coordinateLimit, coordinateLimit),
            y: clamp(rect.y, -coordinateLimit, coordinateLimit),
            w: clamp(rect.width, 0, coordinateLimit),
            h: clamp(rect.height, 0, coordinateLimit))
    }

    /// Clamps a finite double, then rounds toward zero; never traps.
    static func clamp(_ number: Double, _ low: Double, _ high: Double) -> Int {
        Int(min(max(number, low), high).rounded(.towardZero))
    }
}
