import Foundation

/// A chunk's RMS level in whole dBFS (F094). Pure math over samples: it decides nothing, and only the real
/// tap calls it; the controller only ever sees the resulting number.
public enum AudioLevel {
    /// The level of digital silence (and the lowest level reported).
    public static let silence = -120

    /// Full scale 1.0. nil for an empty buffer or any non-finite sample.
    public static func dbfs(float samples: UnsafeBufferPointer<Float>) -> Int? {
        guard !samples.isEmpty else { return nil }
        var sum = 0.0
        for sample in samples {
            guard sample.isFinite else { return nil }
            sum += Double(sample) * Double(sample)
        }
        return dbfs(meanSquare: sum / Double(samples.count))
    }

    /// Full scale 32768. nil for an empty buffer.
    public static func dbfs(int16 samples: UnsafeBufferPointer<Int16>) -> Int? {
        guard !samples.isEmpty else { return nil }
        var sum = 0.0
        for sample in samples {
            let value = Double(sample) / 32_768
            sum += value * value
        }
        return dbfs(meanSquare: sum / Double(samples.count))
    }

    /// 20·log10(rms), rounded to nearest, clamped to −120…0.
    static func dbfs(meanSquare: Double) -> Int {
        guard meanSquare > 0 else { return silence }
        let db = 10 * log10(meanSquare)
        return min(0, max(silence, Int(db.rounded())))
    }
}
