import Foundation
import HCProtocol

/// integrations (ADR 0085): the provider seam behind the calendar, reminders and contacts capabilities. The
/// real one is `EventKitStore` (EventKit and Contacts: every account synced to this Mac); tests use a fake.
/// Values here are raw store facts; `IntegrationTools` caps, cleans and formats them for the wire.
public enum StoreAccess: Sendable, Equatable {
    case granted, denied, undetermined
}

public enum StoreFailure: Error, Sendable, Equatable {
    case notFound, readOnly, failed
}

public struct StoreEvent: Sendable, Equatable {
    public var id: String
    public var title: String
    public var start: Date
    public var end: Date
    public var allDay: Bool
    public var location: String?
    public var calendar: String?
    public var hasAttendees: Bool
    public var url: String?
    public var notes: String?

    public init(
        id: String, title: String, start: Date, end: Date, allDay: Bool = false, location: String? = nil,
        calendar: String? = nil, hasAttendees: Bool = false, url: String? = nil, notes: String? = nil
    ) {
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

    public init(id: String, title: String, due: Date?, list: String?) {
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
    func move(id: String, start: Date, end: Date) -> Result<StoreEvent, StoreFailure>
    /// One event (one occurrence of a repeating one), never more; the event as it was.
    func delete(id: String) -> Result<StoreEvent, StoreFailure>
    /// Incomplete reminders, optionally in the list with that name.
    func reminders(list: String?) async -> [StoreReminder]
    func createReminder(title: String, due: Date?, list: String?) -> Result<String, StoreFailure>
    func complete(reminder id: String) -> Result<Void, StoreFailure>
    func contacts(matching name: String) -> [StoreContact]
}
