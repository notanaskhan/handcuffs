/// F153 (contract § 1.2, Rev 2 R10; ADR 0053): the app's own check of a card's untrusted strings. The brain has
/// already escaped them (hc.session.confirm_render): nothing invisible or layout-changing should be left. The app
/// does not escape again (that would show `\\` twice); it refuses the whole card instead (fail closed), and caps
/// combining marks per base the same way the brain does (a no-op on a correct card).
public enum CardText {
    /// Combining marks kept on one base character; the rest of the run becomes `marks`.
    public static let markCap = 4
    public static let marks = "[+marks]"

    /// Blank look-alikes refused in single-line fields (the brain escapes these too).
    static let fieldBlanks: Set<UInt32> = Set(
        [0x115F, 0x1160, 0x3164, 0xFFA0, 0x2800, 0x180B, 0x180C, 0x180D, 0x180F] + Array(0xFE00...0xFE0F)
            + Array(0xE0100...0xE01EF))

    /// True when no scalar is a control (except `\n` when `newlines`), format, line or paragraph separator,
    /// surrogate, private-use or unassigned character; single-line fields also refuse every blank but U+0020.
    public static func isClean(_ text: String, newlines: Bool) -> Bool {
        text.unicodeScalars.allSatisfy { scalar in
            if scalar == "\n" { return newlines }
            switch scalar.properties.generalCategory {
            case .control, .format, .lineSeparator, .paragraphSeparator, .surrogate, .privateUse, .unassigned:
                return false
            case .spaceSeparator where !newlines && scalar != " ":
                return false
            default:
                return newlines || !fieldBlanks.contains(scalar.value)
            }
        }
    }

    /// At most `markCap` combining marks (Mn/Me) on one base; the rest of the run becomes one `marks` marker.
    public static func capMarks(_ text: String) -> String {
        var out = String.UnicodeScalarView()
        var run = 0
        for scalar in text.unicodeScalars {
            let category = scalar.properties.generalCategory
            guard category == .nonspacingMark || category == .enclosingMark else {
                run = 0
                out.append(scalar)
                continue
            }
            run += 1
            if run <= markCap {
                out.append(scalar)
            } else if run == markCap + 1 {
                out.append(contentsOf: marks.unicodeScalars)
            }
        }
        return String(out)
    }
}
