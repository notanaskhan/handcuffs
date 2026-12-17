import Foundation

/// The wire cap on transcript text: the schema's `maxLength` counts code points, not Swift Characters.
public enum TranscriptText {
    public static let maxScalars = 4000

    /// At most `maxScalars` Unicode scalars, cut after the last whole grapheme cluster that fits.
    public static func cap(_ text: String, maxScalars: Int = maxScalars) -> String {
        guard text.unicodeScalars.count > maxScalars else { return text }
        var used = 0
        var end = text.startIndex
        for index in text.indices {
            let size = text[index].unicodeScalars.count
            guard used + size <= maxScalars else { break }
            used += size
            end = text.index(after: index)
        }
        return String(text[..<end])
    }
}

/// Confidence as a whole percent: the minimum of the finite values, floored, clamped to 0...100.
public enum Confidence {
    public static func pct(_ values: [Double]) -> Int? {
        guard let lowest = values.filter(\.isFinite).min() else { return nil }
        return Int(min(100, max(0, (lowest * 100).rounded(.down))))
    }
}
