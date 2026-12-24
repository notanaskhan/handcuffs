import Foundation
import HCProtocol

/// integrations (ADR 0085): local wall-clock minutes ("YYYY-MM-DDTHH:MM") in the Mac's time zone, cleaned and
/// capped store text, and the join link found in an event. Pure; the calendar is injected for tests.
public struct IntegrationText: Sendable {
    public let calendar: Calendar

    public init(calendar: Calendar) {
        self.calendar = calendar
    }

    /// "2026-12-25T15:00" -> the Date in this calendar's time zone; nil when it isn't exactly a real minute.
    public func date(_ minute: String?) -> Date? {
        guard let minute, minute.count == 16 else { return nil }
        let chars = Array(minute)
        guard chars[4] == "-", chars[7] == "-", chars[10] == "T", chars[13] == ":" else { return nil }
        func num(_ range: Range<Int>) -> Int? {
            let text = String(chars[range])
            return text.allSatisfy(\.isASCII) ? Int(text) : nil
        }
        guard let year = num(0..<4), let month = num(5..<7), let day = num(8..<10), let hour = num(11..<13),
            let min = num(14..<16)
        else { return nil }
        let parts = DateComponents(year: year, month: month, day: day, hour: hour, minute: min)
        guard let made = calendar.date(from: parts), self.minute(made) == minute else { return nil }
        return made
    }

    /// The Date as a local minute (seconds dropped).
    public func minute(_ date: Date) -> String {
        let c = calendar.dateComponents([.year, .month, .day, .hour, .minute], from: date)
        return String(
            format: "%04d-%02d-%02dT%02d:%02d", c.year ?? 0, c.month ?? 0, c.day ?? 0, c.hour ?? 0,
            c.minute ?? 0)
    }

    /// Control and format characters (bidi overrides, zero-width, line breaks) dropped, at most `max` scalars.
    public static func clean(_ text: String?, max: Int) -> String? {
        guard let text else { return nil }
        let kept = text.unicodeScalars.filter { scalar in
            switch scalar.properties.generalCategory {
            case .control, .format, .lineSeparator, .paragraphSeparator, .surrogate, .privateUse, .unassigned:
                return false
            default: return true
            }
        }
        let capped = String(String.UnicodeScalarView(kept.prefix(max))).trimmingCharacters(in: .whitespaces)
        return capped.isEmpty ? nil : capped
    }

    /// An id the wire takes: printable ASCII, 1-300.
    public static func validID(_ id: String) -> Bool {
        (1...300).contains(id.utf8.count) && id.unicodeScalars.allSatisfy { (0x21...0x7E).contains($0.value) }
    }

    /// The first https address in the url, then the location, then the notes (printable ASCII up to the first
    /// space, trailing punctuation dropped, at most 500 characters); nil when there is none.
    public static func joinLink(_ event: StoreEvent) -> String? {
        for text in [event.url, event.location, event.notes].compactMap({ $0 }) {
            guard let start = text.range(of: "https://", options: .caseInsensitive) else { continue }
            var link = ""
            for scalar in text[start.lowerBound...].unicodeScalars {
                guard (0x21...0x7E).contains(scalar.value), !"<>\"".unicodeScalars.contains(scalar) else {
                    break
                }
                link.unicodeScalars.append(scalar)
            }
            while let last = link.last, ".,;:)]}'".contains(last) { link.removeLast() }
            link = "https://" + link.dropFirst(8)
            if link.count > 8, link.count <= 500 { return link }
        }
        return nil
    }
}
