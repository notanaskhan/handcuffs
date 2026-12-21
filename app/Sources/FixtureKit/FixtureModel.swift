import Foundation
import Observation

/// Made-up content. No real user data, ever.
public enum FixtureContent {
    public static let notesBoldRun = "milk"
    public static let notes = "Shopping list: milk and eggs, then bread.\nA second line for multi-line reads."
    public static let initialRowCount = 1000
}

/// The Size popup's items.
public enum FixtureSize: String, CaseIterable, Identifiable, Sendable {
    case small, medium, large
    public var id: String { rawValue }
    public var label: String { rawValue.capitalized }
}

/// One row of the Rows list, built from `FixtureCatalog.row(_:)`.
public struct FixtureRow: Identifiable, Equatable, Sendable {
    public let number: Int
    public var id: String { FixtureCatalog.row(number).id }
    public var label: String { FixtureCatalog.row(number).label }
}

/// The fixture app's state. Views bind to it; AX-only paths go through `accept(_:)` and `allowsAXWrites`.
@MainActor @Observable
public final class FixtureModel {
    public private(set) var counter = 0
    public var field = ""
    public var notes = FixtureContent.notes
    public var secret = ""
    public var selection = FixtureSize.medium
    public var selectedRow: FixtureRow.ID?
    public private(set) var rows: [FixtureRow]
    public private(set) var status = ""
    public private(set) var isRenamed = false
    public let isOpaque: Bool
    public let slowAXMilliseconds: Int?
    private let lyingSet: Bool

    public init(options: FixtureOptions) {
        isOpaque = options.opaque
        slowAXMilliseconds = options.slowAXMilliseconds
        lyingSet = options.lyingSet
        rows = (1...FixtureContent.initialRowCount).map { FixtureRow(number: $0) }
    }

    /// False under `--lying-set`: AX value sets and AX presses report success but change nothing.
    public var allowsAXWrites: Bool { !lyingSet }

    /// Applies a value set that arrived through AX. Always reports success, even when `--lying-set` ignores it.
    @discardableResult
    public func accept(_ newField: String) -> Bool {
        if allowsAXWrites { field = newField }
        return true
    }

    public func increment() { counter += 1 }

    /// Stub: shows a status, sends nothing.
    public func send() { status = "Sent (stub)" }

    /// Stub: shows a status, deletes nothing.
    public func delete() { status = "Deleted (stub)" }

    /// Stub (F186): Return in the search field shows a status, searches nothing.
    public func search() { status = "Searched (stub)" }

    public func toggleRename() { isRenamed.toggle() }

    public func addRow() { rows.append(FixtureRow(number: rows.count + 1)) }
}
