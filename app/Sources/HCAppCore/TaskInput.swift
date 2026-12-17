/// F180 (contract § 3.1, test step 2): what the user typed, made safe to send. Controls (C0/C1 except the
/// whitespace ones), bidi controls and other format characters are dropped (the same set `AppText.sanitise`
/// hides), every run of whitespace or newlines becomes one space, and the ends are trimmed. Length is counted in
/// Unicode scalars, as the brain counts (Python `len`).
public enum TaskInput {
    public enum Check: Equatable, Sendable {
        case empty
        case tooLong
        case ok(String)
    }

    public static func clean(_ text: String) -> String {
        var kept = String.UnicodeScalarView()
        var pendingSpace = false
        for scalar in text.unicodeScalars {
            if scalar.properties.isWhitespace || scalar == "\n" || scalar == "\r" || scalar == "\t" {
                pendingSpace = !kept.isEmpty
                continue
            }
            if AppText.isHidden(scalar) { continue }
            if pendingSpace {
                kept.append(" ")
                pendingSpace = false
            }
            kept.append(scalar)
        }
        return String(kept)
    }

    public static func check(_ text: String) -> Check {
        let cleaned = clean(text)
        if cleaned.isEmpty { return .empty }
        if cleaned.unicodeScalars.count > AppChannelCodec.taskTextMax { return .tooLong }
        return .ok(cleaned)
    }
}
