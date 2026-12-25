import Foundation
import HCProtocol

/// integrations (ADR 0085): the provider seam behind the calendar, reminders and contacts capabilities. The
/// real one is `EventKitStore` (EventKit and Contacts: every account synced to this Mac); tests use a fake.
/// Values here are raw store facts; `IntegrationTools` caps, cleans and formats them for the wire.
public enum StoreAccess: Sendable, Equatable {
    case granted, denied, undetermined
}

public enum StoreFailure: Error, Sendable, Equatable {
    /// `stale`: the item no longer has the facts the gate judged (the check ran inside the store's lock).
    case notFound, readOnly, stale, failed
}

public struct StoreEvent: Sendable, Equatable {
    public var id: String
    public var title: String
    public var start: Date
    public var end: Date
    public var allDay: Bool
    public var location: String?
    public var calendar: String?
    /// Others are notified by a change: attendees, or an organizer who isn't the user (a shared or
    /// delegated calendar's event; security pass 2026-12-25).
    public var hasAttendees: Bool
    public var url: String?
    public var notes: String?
    /// One occurrence of a repeating event.
    public var repeats: Bool

    public init(
        id: String, title: String, start: Date, end: Date, allDay: Bool = false, location: String? = nil,
        calendar: String? = nil, hasAttendees: Bool = false, url: String? = nil, notes: String? = nil,
        repeats: Bool = false
    ) {
        self.repeats = repeats
        self.id = id
        self.title = title
        self.start = start
        self.end = end
        self.allDay = allDay
        self.location = location
        self.calendar = calendar
        self.hasAttendees = hasAttendees
        self.url = url
        self.notes = notes
    }
}

public struct StoreReminder: Sendable, Equatable {
    public var id: String
    public var title: String
    public var due: Date?
    public var list: String?
    /// The list allows changes (a shared read-only list doesn't).
    public var writable: Bool

    public init(id: String, title: String, due: Date?, list: String?, writable: Bool = true) {
        self.writable = writable
        self.id = id
        self.title = title
        self.due = due
        self.list = list
    }
}

public struct StoreContact: Sendable, Equatable {
    public var name: String
    public var emails: [String]
    public var phones: [String]

    public init(name: String, emails: [String], phones: [String]) {
        self.name = name
        self.emails = emails
        self.phones = phones
    }
}

public struct NewEvent: Sendable, Equatable {
    public var title: String
    public var start: Date
    public var end: Date
    public var calendar: String?
    public var location: String?
    public var notes: String?
}

/// Every call may come from the client's serial queue; implementations are thread-safe.
public protocol IntegrationStore: Sendable {
    /// The current permission for that store; never prompts.
    func access(_ capability: IntegrationCapability) -> StoreAccess
    /// Shows the macOS permission prompt (only when `access` is `.undetermined`); true when granted.
    func requestAccess(_ capability: IntegrationCapability) async -> Bool
    func events(from start: Date, to end: Date) -> [StoreEvent]
    func event(id: String) -> StoreEvent?
    func create(_ event: NewEvent) -> Result<StoreEvent, StoreFailure>
    /// The changes re-read the item and run `still` on it inside the same critical section as the save
    /// (security pass 2026-12-25): false is `.stale` and nothing changes.
    func move(id: String, start: Date, end: Date, still: (StoreEvent) -> Bool) -> Result<
        StoreEvent, StoreFailure
    >
    /// One event (one occurrence of a repeating one), never more; the event as it was.
    func delete(id: String, still: (StoreEvent) -> Bool) -> Result<StoreEvent, StoreFailure>
    /// Incomplete reminders, optionally in the list with that name.
    func reminders(list: String?) async -> [StoreReminder]
    /// One incomplete reminder by id.
    func reminder(id: String) -> StoreReminder?
    /// A read-only list is `.readOnly`.
    func createReminder(title: String, due: Date?, list: String?) -> Result<String, StoreFailure>
    func complete(reminder id: String, still: (StoreReminder) -> Bool) -> Result<Void, StoreFailure>
    func contacts(matching name: String) -> [StoreContact]
    /// ADR 0088: distinct contact first names for cloud speech keyterms; empty unless Contacts is granted.
    func firstNames(limit: Int) -> [String]
}

extension IntegrationStore {
    public func firstNames(limit: Int) -> [String] { [] }
}
