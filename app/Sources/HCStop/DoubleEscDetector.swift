import Foundation

/// Stub: implemented in the next commit.
public struct DoubleEscDetector {
    public static let escKeycode: Int64 = 53
    public static let window: TimeInterval = 1.0

    public init(clock: @escaping @Sendable () -> TimeInterval) {}

    public mutating func observe(_ key: KeyDown) -> Bool { false }
}
